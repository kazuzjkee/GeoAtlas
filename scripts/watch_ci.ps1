<#
.SYNOPSIS
    Watches GitHub Actions workflows (CI & Build and Publish Docker Image) for a specific commit SHA.
.DESCRIPTION
    Deterministically waits up to TimeoutMinutes for all required workflows on a pushed commit SHA,
    persisting recovery state (SHA and run IDs), printing workflow URLs and failed step details,
    and returning exit code 0 only when all required workflows complete with conclusion=success.
#>
[CmdletBinding()]
param(
    [string]$Sha = "",
    [string]$Repo = "kazuzjkee/GeoAtlas",
    [string[]]$RequiredWorkflows = @("CI", "Build and Publish Docker Image"),
    [int]$TimeoutMinutes = 20,
    [int]$IntervalSeconds = 30,
    [int]$AppearanceGraceSeconds = 120,
    [string]$StateFile = "",
    [string]$ApiBaseUrl = "https://api.github.com",
    [switch]$PreferGhCli
)

$ErrorActionPreference = "Stop"

if (-not $Sha) {
    $Sha = (& git rev-parse HEAD 2>$null | Out-String).Trim()
}
if (-not $Sha) {
    Write-Error "Unable to resolve commit SHA. Pass -Sha explicitly."
    exit 2
}

if (-not $StateFile) {
    $StateFile = Join-Path $env:TEMP "geoatlas-ci-watch-state.json"
}

function Save-WatchState {
    param([string]$Path, [hashtable]$Data)
    try {
        $dir = Split-Path -Parent $Path
        if ($dir -and -not (Test-Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        $Data | ConvertTo-Json -Depth 6 | Set-Content -Path $Path -Encoding UTF8
    } catch {
        Write-Warning "Failed to persist watch state to ${Path}: $($_.Exception.Message)"
    }
}

function Invoke-GitHubJson {
    param([string]$Uri)
    $headers = @{
        "User-Agent" = "GeoAtlas-CI-Watcher/1.0"
        "Accept"     = "application/vnd.github+json"
    }
    if ($env:GITHUB_TOKEN) {
        $headers["Authorization"] = "Bearer $($env:GITHUB_TOKEN)"
    }
    $lastErr = $null
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            return Invoke-RestMethod -Uri $Uri -Headers $headers -TimeoutSec 20
        } catch {
            $lastErr = $_
            if ($attempt -lt 3) {
                Start-Sleep -Seconds ([Math]::Min(5, $IntervalSeconds))
            }
        }
    }
    throw $lastErr
}

function Get-FailedStepSummary {
    param([string]$Base, [string]$Repository, [long]$RunId)
    $failedLines = @()
    try {
        $jobsResp = Invoke-GitHubJson -Uri "$Base/repos/$Repository/actions/runs/$RunId/jobs?per_page=50"
        foreach ($job in ($jobsResp.jobs | Where-Object { $_.conclusion -and $_.conclusion -ne "success" -and $_.conclusion -ne "skipped" })) {
            $badSteps = @($job.steps | Where-Object { $_.conclusion -and $_.conclusion -ne "success" -and $_.conclusion -ne "skipped" } | ForEach-Object { "$($_.name) [$($_.conclusion)]" })
            if ($badSteps.Count -gt 0) {
                $failedLines += "  - Job '$($job.name)' ($($job.conclusion)): " + ($badSteps -join ", ")
            } else {
                $failedLines += "  - Job '$($job.name)' ($($job.conclusion))"
            }
        }
    } catch {
        $failedLines += "  - Failed to load job step details: $($_.Exception.Message)"
    }
    return $failedLines
}

Write-Output "GeoAtlas CI Watcher: repo=$Repo sha=$Sha timeout=${TimeoutMinutes}m interval=${IntervalSeconds}s"
Save-WatchState -Path $StateFile -Data @{
    sha        = $Sha
    repo       = $Repo
    started_at = (Get-Date).ToUniversalTime().ToString("o")
    runs       = @()
    status     = "watching"
}

$useGh = $false
if ($PreferGhCli -and (Get-Command gh -ErrorAction SilentlyContinue)) {
    $useGh = $true
}

$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
$appearanceDeadline = (Get-Date).AddSeconds($AppearanceGraceSeconds)
$ghWatched = @{}

while ((Get-Date) -lt $deadline) {
    $runs = @()
    try {
        $resp = Invoke-GitHubJson -Uri "$ApiBaseUrl/repos/$Repo/actions/runs?head_sha=$Sha&per_page=30"
        if ($resp.workflow_runs) {
            $runs = @($resp.workflow_runs)
        }
    } catch {
        Write-Warning "Transient network/API error querying runs for ${Sha}: $($_.Exception.Message)"
        if ((Get-Date) -ge $deadline) { break }
        Start-Sleep -Seconds ([Math]::Max(1, $IntervalSeconds))
        continue
    }

    $matchedByName = @{}
    foreach ($wfName in $RequiredWorkflows) {
        $hit = $runs | Where-Object { $_.name -eq $wfName } | Sort-Object created_at -Descending | Select-Object -First 1
        if ($hit) {
            $matchedByName[$wfName] = $hit
        }
    }

    $stateRuns = @()
    foreach ($k in $matchedByName.Keys) {
        $r = $matchedByName[$k]
        $stateRuns += @{
            id         = $r.id
            name       = $r.name
            status     = $r.status
            conclusion = $r.conclusion
            html_url   = $r.html_url
        }
    }
    Save-WatchState -Path $StateFile -Data @{
        sha        = $Sha
        repo       = $Repo
        updated_at = (Get-Date).ToUniversalTime().ToString("o")
        runs       = $stateRuns
        status     = "polling"
    }

    if ($useGh) {
        foreach ($wfName in $RequiredWorkflows) {
            $r = $matchedByName[$wfName]
            if ($r -and $r.status -ne "completed" -and -not $ghWatched.ContainsKey($r.id)) {
                $ghWatched[$r.id] = $true
                & gh run watch $r.id --repo $Repo --exit-status --interval $IntervalSeconds | Out-Host
            }
        }
    }

    $missing = @($RequiredWorkflows | Where-Object { -not $matchedByName.ContainsKey($_) })
    if ($missing.Count -gt 0 -and (Get-Date) -lt $appearanceDeadline) {
        Write-Output "Waiting for workflows to appear: $($missing -join ', ')..."
        Start-Sleep -Seconds ([Math]::Max(1, [Math]::Min($IntervalSeconds, 10)))
        continue
    }

    $pending = @()
    $bad = @()
    $succeeded = @()

    foreach ($wfName in $RequiredWorkflows) {
        if (-not $matchedByName.ContainsKey($wfName)) {
            $bad += @{ name = $wfName; status = "missing"; conclusion = "missing"; html_url = ""; id = 0 }
            continue
        }
        $r = $matchedByName[$wfName]
        $st = [string]$r.status
        $conc = [string]$r.conclusion
        if ($st -ne "completed" -or -not $conc) {
            $pending += $r
        } elseif ($conc -eq "success") {
            $succeeded += $r
        } else {
            # Distinguish failure, cancelled, skipped explicitly
            $bad += $r
        }
    }

    foreach ($r in $bad) {
        Write-Output "WORKFLOW UNHEALTHY: $($r.name) status=$($r.status) conclusion=$($r.conclusion) url=$($r.html_url)"
        if ($r.id -gt 0) {
            foreach ($line in (Get-FailedStepSummary -Base $ApiBaseUrl -Repository $Repo -RunId $r.id)) {
                Write-Output $line
            }
        }
    }

    if ($bad.Count -gt 0 -and $pending.Count -eq 0) {
        Save-WatchState -Path $StateFile -Data @{
            sha        = $Sha
            repo       = $Repo
            updated_at = (Get-Date).ToUniversalTime().ToString("o")
            runs       = $stateRuns
            status     = "failed"
        }
        exit 1
    }

    if ($bad.Count -eq 0 -and $pending.Count -eq 0 -and $succeeded.Count -eq $RequiredWorkflows.Count) {
        foreach ($r in $succeeded) {
            Write-Output "WORKFLOW PASSED: $($r.name) [$($r.conclusion)] $($r.html_url)"
        }
        Save-WatchState -Path $StateFile -Data @{
            sha        = $Sha
            repo       = $Repo
            updated_at = (Get-Date).ToUniversalTime().ToString("o")
            runs       = $stateRuns
            status     = "success"
        }
        exit 0
    }

    $pendingDesc = @($pending | ForEach-Object { "$($_.name): $($_.status)" }) -join "; "
    Write-Output "Pending ($pendingDesc); next check in ${IntervalSeconds}s..."
    Start-Sleep -Seconds ([Math]::Max(1, $IntervalSeconds))
}

Write-Error "CI watch timed out after $TimeoutMinutes minutes for SHA $Sha."
Save-WatchState -Path $StateFile -Data @{
    sha        = $Sha
    repo       = $Repo
    updated_at = (Get-Date).ToUniversalTime().ToString("o")
    status     = "timeout"
}
exit 3
