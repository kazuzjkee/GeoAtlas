var _root = typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this);

function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

(function initGeoAtlasLeafletHooks() {
    if (typeof window === 'undefined' || !window.L || window._geoatlasLeafletHooksInitialized) return;
    window._geoatlasLeafletHooksInitialized = true;
    window._geoatlasLayerControls = window._geoatlasLayerControls || [];

    const FALLBACK_PROVIDERS = [
        {
            url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
            options: {
                attribution: 'Tiles &copy; Esri &mdash; World Street Map',
                minZoom: 0,
                maxZoom: 18,
                _isGeoAtlasFallback: true
            }
        },
        {
            url: 'https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png',
            options: {
                attribution: '&copy; OpenStreetMap contributors',
                subdomains: 'abc',
                minZoom: 0,
                maxZoom: 19,
                _isGeoAtlasFallback: true
            }
        }
    ];

    window._geoatlasAttachTileFallback = function(layer) {
        if (!layer || layer._geoatlasFallbackBound || (layer.options && layer.options._isGeoAtlasFallback)) return;
        layer._geoatlasFallbackBound = true;

        let tileLoaded = false;
        let tileErrors = 0;

        function activateFallback(reason) {
            if (layer._geoatlasFallbackTriggered) return;
            const map = layer._map || (typeof getMapObject === 'function' ? getMapObject() : null);
            if (!map) return;

            layer._geoatlasFallbackTriggered = true;
            console.warn('[GeoAtlas] Основная подложка недоступна (' + reason + '), переключение на резервный провайдер.');

            function tryProvider(idx) {
                if (idx >= FALLBACK_PROVIDERS.length) return;
                const cfg = FALLBACK_PROVIDERS[idx];
                const fbLayer = L.tileLayer(cfg.url, cfg.options);
                let fbLoaded = false;
                let fbErrors = 0;

                fbLayer.on('tileload', function() { fbLoaded = true; });
                fbLayer.on('tileerror', function() {
                    if (fbLoaded) return;
                    fbErrors++;
                    if (fbErrors >= 4) {
                        fbErrors = -9999;
                        try { map.removeLayer(fbLayer); } catch (e) {}
                        tryProvider(idx + 1);
                    }
                });

                try {
                    if (window._geoatlasActiveFallbackLayer && map.hasLayer(window._geoatlasActiveFallbackLayer)) {
                        map.removeLayer(window._geoatlasActiveFallbackLayer);
                    }
                    if (map.hasLayer(layer)) {
                        map.removeLayer(layer);
                    }
                    fbLayer.addTo(map);
                    if (typeof fbLayer.setZIndex === 'function') fbLayer.setZIndex(0);
                    window._geoatlasActiveFallbackLayer = fbLayer;
                } catch (e) {
                    console.warn('[GeoAtlas] Не удалось активировать резервную подложку:', e);
                }
            }

            tryProvider(0);
        }

        layer.on('add', function() {
            const rawUrl = this._url || '';
            if (window.location.protocol === 'file:' && rawUrl.startsWith('/')) {
                setTimeout(function() { activateFallback('file:// protocol'); }, 0);
                return;
            }
            tileLoaded = false;
            tileErrors = 0;
        });

        layer.on('tileload', function() {
            tileLoaded = true;
        });

        layer.on('tileerror', function() {
            if (tileLoaded || layer._geoatlasFallbackTriggered) return;
            tileErrors++;
            if (tileErrors >= 4) {
                activateFallback('tile load error');
            }
        });
    };

    if (L.Map && L.Map.addInitHook) {
        L.Map.addInitHook(function() {
            if (!this.getContainer().classList.contains('folium-map')) return;
            window._leaflet_map = this;
            restoreAtlasLegend(this);
            this.on('baselayerchange', function(ev) {
                if (window._geoatlasTelemetryReady && !window._geoatlasActiveFallbackLayer) {
                    sendGeoTelemetry('layer_toggle', `${window.currentRegionKey || ''}:${ev?.name || 'base'}`);
                }
                if (window._geoatlasActiveFallbackLayer && ev && ev.layer !== window._geoatlasActiveFallbackLayer) {
                    try {
                        if (this.hasLayer(window._geoatlasActiveFallbackLayer)) {
                            this.removeLayer(window._geoatlasActiveFallbackLayer);
                        }
                    } catch (e) {}
                    window._geoatlasActiveFallbackLayer = null;
                }
                if (ev && ev.layer) {
                    ev.layer._geoatlasFallbackTriggered = false;
                }
            });
            this.on('overlayadd overlayremove', function(ev) {
                if (window._geoatlasTelemetryReady) {
                    sendGeoTelemetry('layer_toggle', `${window.currentRegionKey || ''}:${ev?.name || 'overlay'}`);
                }
            });
        });
    }

    if (L.TileLayer && L.TileLayer.addInitHook) {
        L.TileLayer.addInitHook(function() {
            window._geoatlasAttachTileFallback(this);
        });
    }

    if (L.Control && L.Control.Layers && L.Control.Layers.addInitHook) {
        L.Control.Layers.addInitHook(function() {
            window._geoatlasLayerControls.push(this);
            this.options.collapsed = window.innerWidth < 1024;

            if (!this._geoatlasOrigCollapse) {
                this._geoatlasOrigCollapse = this.collapse;
                this.collapse = function() {
                    if (window.innerWidth >= 1024) {
                        return typeof this.expand === 'function' ? this.expand() : this;
                    }
                    return this._geoatlasOrigCollapse.apply(this, arguments);
                };
            }
        });
    }
})();

var QUESTION_TIME_LIMIT = 20;

class ExamProctorClass {
    #violations = 0;
    #isActive = false;
    #isExam = false;
    #status = 'passed';
    #token = '';
    #category = 'mixed';
    #questionCount = 15;
    #timeLimitMinutes = 10;
    #timeRemaining = 600;
    #globalTimer = null;
    #blurCooldown = false;
    #syncSessionId = null;
    #syncGroupName = null;
    #syncRemainingSec = null;
    #syncHeartbeatTimer = null;
    #syncTeacherId = null;

    get isExam() { return this.#isExam; }
    set isExam(v) { this.#isExam = Boolean(v); }

    get active() { return this.#isActive; }
    enable() { this.#isActive = true; }
    disable() { this.#isActive = false; }

    get violations() { return this.#violations; }
    recordViolation() {
        this.#violations++;
        if (this.#violations >= 2) {
            this.#status = 'cheating_detected';
        } else if (this.#violations === 1) {
            this.#status = 'warning';
        }
        return this.#violations;
    }

    resetViolations(force = false) {
        if (force || !this.#isExam) {
            this.#violations = 0;
            this.#status = 'passed';
        }
    }

    get status() { return this.#status; }
    set status(v) { this.#status = String(v || 'passed'); }

    get token() { return this.#token; }
    set token(v) { this.#token = String(v || ''); }

    get category() { return this.#category; }
    set category(v) { this.#category = v; }

    get questionCount() { return this.#questionCount; }
    set questionCount(v) { this.#questionCount = Number(v) || 15; }

    get timeLimitMinutes() { return this.#timeLimitMinutes; }
    set timeLimitMinutes(v) { this.#timeLimitMinutes = Number(v) || 10; }

    get timeRemaining() { return this.#timeRemaining; }
    set timeRemaining(v) { this.#timeRemaining = Number(v); }

    get globalTimer() { return this.#globalTimer; }
    set globalTimer(v) { this.#globalTimer = v; }

    get blurCooldown() { return this.#blurCooldown; }
    set blurCooldown(v) { this.#blurCooldown = Boolean(v); }

    get syncSessionId() { return this.#syncSessionId; }
    set syncSessionId(v) { this.#syncSessionId = v; }

    get syncGroupName() { return this.#syncGroupName; }
    set syncGroupName(v) { this.#syncGroupName = v; }

    get syncRemainingSec() { return this.#syncRemainingSec; }
    set syncRemainingSec(v) { this.#syncRemainingSec = v; }

    get syncHeartbeatTimer() { return this.#syncHeartbeatTimer; }
    set syncHeartbeatTimer(v) { this.#syncHeartbeatTimer = v; }

    get syncTeacherId() { return this.#syncTeacherId; }
    set syncTeacherId(v) { this.#syncTeacherId = v; }

    reset() {
        this.#isExam = false;
        this.#isActive = false;
        this.#violations = 0;
        this.#status = 'passed';
        this.#token = '';
        this.#globalTimer = null;
        this.#blurCooldown = false;
        this.#syncTeacherId = null;
    }
}

class QuizManagerClass {
    constructor() {
        this.currentQuiz = null;
        this.currentQuestion = 0;
        this.score = 0;
        this.maxPossibleScore = 0;
        this.totalQuestions = 10;
        this.quizData = [];
        this.selectedOption = null;
        this.clickMarker = null;
        this.resultMarker = null;
        this.resultLine = null;
        this.popupsDisabled = false;
        this.highlightedDistrictLayer = null;
        this.highlightedRiverLayers = [];
        this.timerEnabled = false;
        this.questionTimer = null;
        this.timeLeft = QUESTION_TIME_LIMIT;
        this.quizStartTime = 0;
        this.studyCategory = 'districts';
        this.studyQueue = [];
        this.studyIndex = 0;
        this.studyCenterMarker = null;
        this.currentSessionMistakes = [];
        this.currentSessionMistakesDetails = [];
    }

    reset() {
        this.currentSessionMistakes = [];
        this.currentSessionMistakesDetails = [];
        this.currentQuiz = null;
        this.currentQuestion = 0;
        this.score = 0;
        this.maxPossibleScore = 0;
        this.selectedOption = null;
        this.clickMarker = null;
        this.resultMarker = null;
        this.resultLine = null;
        this.popupsDisabled = false;
        this.highlightedDistrictLayer = null;
        this.highlightedRiverLayers = [];
        this.timeLeft = QUESTION_TIME_LIMIT;
    }
}

class PuzzleEngineClass {
    constructor() {
        this.isPuzzleMode = false;
        this.districts = [];
        this.unplacedQueue = [];
        this.activePiece = null;
        this.anchorDistrict = null;
        this.placedDistricts = new Set();
        this.slotLayers = {};
        this.placedMarkers = [];
        this.outlineLayer = null;
        this.timerInterval = null;
        this.startTime = 0;
        this.mistakes = 0;
        this.hintsUsed = 0;
        this.token = '';
        this.savedLayerStyles = [];
    }

    reset() {
        this.isPuzzleMode = false;
        this.districts = [];
        this.unplacedQueue = [];
        this.activePiece = null;
        this.anchorDistrict = null;
        this.placedDistricts.clear();
        this.slotLayers = {};
        this.placedMarkers = [];
        this.outlineLayer = null;
        this.timerInterval = null;
        this.mistakes = 0;
        this.hintsUsed = 0;
        this.token = '';
    }
}

var ExamProctor = _root.ExamProctor || new ExamProctorClass();
var QuizManager = _root.QuizManager || new QuizManagerClass();
var PuzzleEngine = _root.PuzzleEngine || new PuzzleEngineClass();

_root.ExamProctor = ExamProctor;
_root.QuizManager = QuizManager;
_root.PuzzleEngine = PuzzleEngine;

Object.defineProperty(_root, 'currentQuiz', { get() { return QuizManager.currentQuiz; }, set(v) { QuizManager.currentQuiz = v; }, configurable: true });
Object.defineProperty(_root, 'currentQuestion', { get() { return QuizManager.currentQuestion; }, set(v) { QuizManager.currentQuestion = v; }, configurable: true });
Object.defineProperty(_root, 'score', { get() { return QuizManager.score; }, set(v) { QuizManager.score = v; }, configurable: true });
Object.defineProperty(_root, 'maxPossibleScore', { get() { return QuizManager.maxPossibleScore; }, set(v) { QuizManager.maxPossibleScore = v; }, configurable: true });
Object.defineProperty(_root, 'totalQuestions', { get() { return QuizManager.totalQuestions; }, set(v) { QuizManager.totalQuestions = v; }, configurable: true });
Object.defineProperty(_root, 'quizData', { get() { return QuizManager.quizData; }, set(v) { QuizManager.quizData = v; }, configurable: true });
Object.defineProperty(_root, 'selectedOption', { get() { return QuizManager.selectedOption; }, set(v) { QuizManager.selectedOption = v; }, configurable: true });
Object.defineProperty(_root, 'clickMarker', { get() { return QuizManager.clickMarker; }, set(v) { QuizManager.clickMarker = v; }, configurable: true });
Object.defineProperty(_root, 'resultMarker', { get() { return QuizManager.resultMarker; }, set(v) { QuizManager.resultMarker = v; }, configurable: true });
Object.defineProperty(_root, 'resultLine', { get() { return QuizManager.resultLine; }, set(v) { QuizManager.resultLine = v; }, configurable: true });
Object.defineProperty(_root, 'popupsDisabled', { get() { return QuizManager.popupsDisabled; }, set(v) { QuizManager.popupsDisabled = v; }, configurable: true });
Object.defineProperty(_root, 'highlightedDistrictLayer', { get() { return QuizManager.highlightedDistrictLayer; }, set(v) { QuizManager.highlightedDistrictLayer = v; }, configurable: true });
Object.defineProperty(_root, 'highlightedRiverLayers', { get() { return QuizManager.highlightedRiverLayers; }, set(v) { QuizManager.highlightedRiverLayers = v; }, configurable: true });
Object.defineProperty(_root, 'timerEnabled', { get() { return QuizManager.timerEnabled; }, set(v) { QuizManager.timerEnabled = v; }, configurable: true });
Object.defineProperty(_root, 'questionTimer', { get() { return QuizManager.questionTimer; }, set(v) { QuizManager.questionTimer = v; }, configurable: true });
Object.defineProperty(_root, 'timeLeft', { get() { return QuizManager.timeLeft; }, set(v) { QuizManager.timeLeft = v; }, configurable: true });
Object.defineProperty(_root, 'quizStartTime', { get() { return QuizManager.quizStartTime; }, set(v) { QuizManager.quizStartTime = v; }, configurable: true });
Object.defineProperty(_root, 'studyCategory', { get() { return QuizManager.studyCategory; }, set(v) { QuizManager.studyCategory = v; }, configurable: true });
Object.defineProperty(_root, 'studyQueue', { get() { return QuizManager.studyQueue; }, set(v) { QuizManager.studyQueue = v; }, configurable: true });
Object.defineProperty(_root, 'studyIndex', { get() { return QuizManager.studyIndex; }, set(v) { QuizManager.studyIndex = v; }, configurable: true });
Object.defineProperty(_root, 'studyCenterMarker', { get() { return QuizManager.studyCenterMarker; }, set(v) { QuizManager.studyCenterMarker = v; }, configurable: true });
Object.defineProperty(_root, 'currentSessionMistakes', { get() { return QuizManager.currentSessionMistakes; }, set(v) { QuizManager.currentSessionMistakes = v; }, configurable: true });
Object.defineProperty(_root, 'currentSessionMistakesDetails', { get() { return QuizManager.currentSessionMistakesDetails; }, set(v) { QuizManager.currentSessionMistakesDetails = v; }, configurable: true });

Object.defineProperty(_root, 'isExamMode', { get() { return ExamProctor.isExam; }, set(v) { ExamProctor.isExam = Boolean(v); }, configurable: true });
Object.defineProperty(_root, 'examCategory', { get() { return ExamProctor.category; }, set(v) { ExamProctor.category = v; }, configurable: true });
Object.defineProperty(_root, 'examQuestionCount', { get() { return ExamProctor.questionCount; }, set(v) { ExamProctor.questionCount = v; }, configurable: true });
Object.defineProperty(_root, 'examTimeLimitMinutes', { get() { return ExamProctor.timeLimitMinutes; }, set(v) { ExamProctor.timeLimitMinutes = v; }, configurable: true });
Object.defineProperty(_root, 'examTimeRemaining', { get() { return ExamProctor.timeRemaining; }, set(v) { ExamProctor.timeRemaining = v; }, configurable: true });
Object.defineProperty(_root, 'examGlobalTimer', { get() { return ExamProctor.globalTimer; }, set(v) { ExamProctor.globalTimer = v; }, configurable: true });
Object.defineProperty(_root, 'examCheatingViolations', {
    get() { return ExamProctor.violations; },
    set(v) {
        if (v === 0 && !ExamProctor.isExam) {
            ExamProctor.resetViolations();
        }
    },
    configurable: true
});
Object.defineProperty(_root, 'examStatus', { get() { return ExamProctor.status; }, set(v) { ExamProctor.status = v; }, configurable: true });
Object.defineProperty(_root, 'examToken', { get() { return ExamProctor.token; }, set(v) { ExamProctor.token = v; }, configurable: true });
Object.defineProperty(_root, 'antiCheatActive', {
    get() { return ExamProctor.active; },
    set(v) { if (v) ExamProctor.enable(); else ExamProctor.disable(); },
    configurable: true
});
Object.defineProperty(_root, 'blurCooldown', { get() { return ExamProctor.blurCooldown; }, set(v) { ExamProctor.blurCooldown = v; }, configurable: true });
Object.defineProperty(_root, 'currentSyncSessionId', { get() { return ExamProctor.syncSessionId; }, set(v) { ExamProctor.syncSessionId = v; }, configurable: true });
Object.defineProperty(_root, 'currentSyncGroupName', { get() { return ExamProctor.syncGroupName; }, set(v) { ExamProctor.syncGroupName = v; }, configurable: true });
Object.defineProperty(_root, 'currentSyncTeacherId', { get() { return ExamProctor.syncTeacherId; }, set(v) { ExamProctor.syncTeacherId = v; }, configurable: true });
Object.defineProperty(_root, 'syncExamRemainingSec', { get() { return ExamProctor.syncRemainingSec; }, set(v) { ExamProctor.syncRemainingSec = v; }, configurable: true });
Object.defineProperty(_root, 'syncSessionHeartbeatTimer', { get() { return ExamProctor.syncHeartbeatTimer; }, set(v) { ExamProctor.syncHeartbeatTimer = v; }, configurable: true });

Object.defineProperty(_root, 'isPuzzleMode', { get() { return PuzzleEngine.isPuzzleMode; }, set(v) { PuzzleEngine.isPuzzleMode = Boolean(v); }, configurable: true });
Object.defineProperty(_root, 'puzzleDistricts', { get() { return PuzzleEngine.districts; }, set(v) { PuzzleEngine.districts = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleUnplacedQueue', { get() { return PuzzleEngine.unplacedQueue; }, set(v) { PuzzleEngine.unplacedQueue = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleActivePiece', { get() { return PuzzleEngine.activePiece; }, set(v) { PuzzleEngine.activePiece = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleAnchorDistrict', { get() { return PuzzleEngine.anchorDistrict; }, set(v) { PuzzleEngine.anchorDistrict = v; }, configurable: true });
Object.defineProperty(_root, 'puzzlePlacedDistricts', { get() { return PuzzleEngine.placedDistricts; }, set(v) { PuzzleEngine.placedDistricts = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleSlotLayers', { get() { return PuzzleEngine.slotLayers; }, set(v) { PuzzleEngine.slotLayers = v; }, configurable: true });
Object.defineProperty(_root, 'puzzlePlacedMarkers', { get() { return PuzzleEngine.placedMarkers; }, set(v) { PuzzleEngine.placedMarkers = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleOutlineLayer', { get() { return PuzzleEngine.outlineLayer; }, set(v) { PuzzleEngine.outlineLayer = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleTimerInterval', { get() { return PuzzleEngine.timerInterval; }, set(v) { PuzzleEngine.timerInterval = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleStartTime', { get() { return PuzzleEngine.startTime; }, set(v) { PuzzleEngine.startTime = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleMistakes', { get() { return PuzzleEngine.mistakes; }, set(v) { PuzzleEngine.mistakes = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleHintsUsed', { get() { return PuzzleEngine.hintsUsed; }, set(v) { PuzzleEngine.hintsUsed = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleToken', { get() { return PuzzleEngine.token; }, set(v) { PuzzleEngine.token = v; }, configurable: true });
Object.defineProperty(_root, 'puzzleSavedLayerStyles', { get() { return PuzzleEngine.savedLayerStyles; }, set(v) { PuzzleEngine.savedLayerStyles = v; }, configurable: true });

var PUZZLE_PALETTE = [
    '#38BDF8', '#34D399', '#F472B6', '#A78BFA',
    '#FBBF24', '#60A5FA', '#4ADE80', '#FB7185',
    '#818CF8', '#F59E0B', '#2DD4BF', '#C084FC',
    '#E879F9', '#22C55E', '#38BDF8', '#FB923C'
];

function getPuzzlePieceColor(index) {
    return PUZZLE_PALETTE[index % PUZZLE_PALETTE.length];
}

function getDistrictsData() {
    return window._dynamicDistricts || (typeof EMBEDDED_DISTRICTS !== 'undefined' ? EMBEDDED_DISTRICTS : []);
}
function getRiversData() {
    return window._dynamicRivers || (typeof EMBEDDED_RIVERS !== 'undefined' ? EMBEDDED_RIVERS : []);
}
function getCentersData() {
    return window._dynamicCenters || (typeof EMBEDDED_CENTERS !== 'undefined' ? EMBEDDED_CENTERS : []);
}
function getNeighborsData() {
    return window._dynamicNeighbors || (typeof EMBEDDED_NEIGHBORS !== 'undefined' ? EMBEDDED_NEIGHBORS : []);
}
function getPuzzleData() {
    return window._dynamicPuzzleData || (typeof EMBEDDED_PUZZLE_DATA !== 'undefined' ? EMBEDDED_PUZZLE_DATA : []);
}

async function ensurePuzzleData() {
    const region = resolveRegionKey(window.currentRegionKey);
    const existing = getPuzzleData();
    if (window._puzzleDataRegion === region && existing && existing.length >= 2) return existing;
    if (window._puzzleDataRegion !== region || !window._puzzleDataPromise) {
        window._puzzleDataRegion = region;
        window._puzzleDataPromise = fetch(`/api/region/${encodeURIComponent(region)}/puzzle`, {
            credentials: 'same-origin', cache: 'no-store'
        }).then(async response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (!Array.isArray(data.puzzle_data) || data.puzzle_data.length < 2) {
                throw new Error('В этом регионе нет достаточных данных для пазла');
            }
            window._dynamicPuzzleData = data.puzzle_data;
            window._dynamicOutline = data.outline_geojson;
            return data.puzzle_data;
        }).catch(error => {
            window._puzzleDataPromise = null;
            throw error;
        });
    }
    return window._puzzleDataPromise;
}
function getRegionOutlineData() {
    return window._dynamicOutline || (typeof REGION_OUTLINE_GEOJSON !== 'undefined' ? REGION_OUTLINE_GEOJSON : null);
}
function getRegionBoundsData() {
    return window._dynamicBounds || (typeof REGION_BOUNDS !== 'undefined' ? REGION_BOUNDS : null);
}

function initServerRegionContext() {
    let ctx = null;
    if (typeof window !== 'undefined' && window.SERVER_REGION_CONTEXT && typeof window.SERVER_REGION_CONTEXT === 'object') {
        ctx = Object.assign({}, window.SERVER_REGION_CONTEXT);
    } else if (typeof document !== 'undefined') {
        const scriptEl = document.getElementById('server-region-context');
        if (scriptEl && scriptEl.textContent) {
            try {
                ctx = JSON.parse(scriptEl.textContent);
            } catch (e) {}
        }
    }

    if (typeof document !== 'undefined' && document.body && document.body.dataset) {
        const ds = document.body.dataset;
        if (ds.region) {
            ctx = ctx || {};
            ctx.region = ctx.region || ds.region;
            ctx.title = ctx.title || ds.regionTitle;
            if (ds.centerLat && ds.centerLng) {
                ctx.center = ctx.center || [parseFloat(ds.centerLat), parseFloat(ds.centerLng)];
            }
            if (ds.zoom) {
                ctx.zoom = ctx.zoom || parseInt(ds.zoom, 10);
            }
            if (ds.mapUrl) {
                ctx.map_url = ctx.map_url || ds.mapUrl;
            }
        }
    }

    if (ctx && ctx.region) {
        const cleanKey = resolveRegionKey(ctx.region);
        window.SERVER_REGION_CONTEXT = ctx;
        window.currentRegionKey = cleanKey;
        window.currentRegionTitle = ctx.title || getRegionName(cleanKey);
        if (ctx.center) window.serverMapCenter = ctx.center;
        if (ctx.zoom) window.serverMapZoom = ctx.zoom;
        return ctx;
    }
    return null;
}
window.initServerRegionContext = initServerRegionContext;
try { initServerRegionContext(); } catch(e) {}

function resolveRegionKey(raw) {
    let s = raw;
    if (!s) {
        if (typeof window !== 'undefined' && window.SERVER_REGION_CONTEXT && window.SERVER_REGION_CONTEXT.region) {
            s = window.SERVER_REGION_CONTEXT.region;
        } else if (typeof document !== 'undefined' && document.body && document.body.dataset && document.body.dataset.region) {
            s = document.body.dataset.region;
        } else if (typeof window !== 'undefined' && window.currentRegionKey) {
            return window.currentRegionKey;
        }
        if (!s) {
            try {
                const params = new URLSearchParams(window.location.search);
                s = params.get('region') || params.get('map') || '';
            } catch (e) {}
        }
        if (!s && typeof window !== 'undefined' && window.location && window.location.pathname) {
            const pathParts = window.location.pathname.split('/');
            const pageName = (pathParts.pop() || '').toLowerCase();
            if (pageName && pageName !== 'index.html' && pageName !== 'admin.html') {
                s = pageName;
            }
        }
    }
    if (!s) return 'rostov';

    s = String(s).toLowerCase().trim()
        .replace(/_quiz_map\.html$/, '')
        .replace(/\.html$/, '');

    if (s.includes('krasnodar') || s.includes('краснодар')) return 'krasnodar';
    if (s.includes('adygey') || s.includes('адыге')) return 'adygey';
    if (s.includes('volgograd') || s.includes('волгоград')) return 'volgograd';
    if (s.includes('astrakhan') || s.includes('астрахан')) return 'astrakhan';
    if (s.includes('stavropol') || s.includes('ставропол')) return 'stavropol';
    if (s.includes('russia') || s.includes('росси')) return 'russia';
    if (s.includes('dagestan') || s.includes('дагестан')) return 'dagestan';
    if (s.includes('chechnya') || s.includes('чеч')) return 'chechnya';
    if (s.includes('crimea') || s.includes('крым')) return 'crimea';
    if (s.includes('rostov') || s.includes('ростов')) return 'rostov';

    const clean = s.replace(/[^a-z0-9_]/gi, '');
    return clean || 'rostov';
}

function getRegionName(key) {
    const k = resolveRegionKey(key);
    const names = {
        'rostov': 'Ростовская область',
        'krasnodar': 'Краснодарский край',
        'adygey': 'Республика Адыгея',
        'volgograd': 'Волгоградская область',
        'astrakhan': 'Астраханская область',
        'stavropol': 'Ставропольский край',
        'russia': 'Российская Федерация',
        'dagestan': 'Республика Дагестан',
        'chechnya': 'Чеченская Республика',
        'crimea': 'Республика Крым'
    };
    return names[k] || (k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, ' '));
}

function getResultsStorageKey() {
    const account = getCurrentStudentInfo();
    return `geoatlas_quiz_results_v2:${account?.id ? `user:${account.id}` : 'guest'}`;
}

function sendGeoTelemetry(eventType, target) {
    try {
        fetch('/api/telemetry/event', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'same-origin',
            body: JSON.stringify({ event_type: eventType, target: String(target || '') }),
            keepalive: true
        }).catch(() => {});
    } catch (e) {}
}

// Folium initializes layers before the page has finished loading. Only later
// Leaflet control actions count as user layer changes.
window.addEventListener('load', () => { window._geoatlasTelemetryReady = true; });
const _geoatlasOpenedRegions = new Set();
function recordRegionOpen(region) {
    if (_geoatlasOpenedRegions.has(region)) return;
    _geoatlasOpenedRegions.add(region);
    sendGeoTelemetry('map_open', region);
}

async function loadRegionData(regionKey) {
    if (!regionKey) return false;
    const resolved = resolveRegionKey(regionKey);
    if (window.currentRegionKey && window.currentRegionKey !== resolved) {
        window._dynamicPuzzleData = null;
        window._dynamicOutline = null;
        window._puzzleDataPromise = null;
    }
    window.currentRegionKey = resolved;

    const currentFile = (window.location.pathname || '').split('/').pop() || '';
    const targetMapFile = `${resolved}_quiz_map.html`;

        if ((currentFile === targetMapFile || currentFile.includes(resolved)) && typeof EMBEDDED_DISTRICTS !== 'undefined') {
        window._dynamicDistricts = EMBEDDED_DISTRICTS;
        if (typeof EMBEDDED_CENTERS !== 'undefined') window._dynamicCenters = EMBEDDED_CENTERS;
        if (typeof EMBEDDED_NEIGHBORS !== 'undefined') window._dynamicNeighbors = EMBEDDED_NEIGHBORS;
        if (typeof EMBEDDED_RIVERS !== 'undefined') window._dynamicRivers = EMBEDDED_RIVERS;
        if (typeof EMBEDDED_PUZZLE_DATA !== 'undefined') window._dynamicPuzzleData = EMBEDDED_PUZZLE_DATA;
        if (typeof REGION_OUTLINE_GEOJSON !== 'undefined') window._dynamicOutline = REGION_OUTLINE_GEOJSON;
        if (typeof REGION_BOUNDS !== 'undefined') window._dynamicBounds = REGION_BOUNDS;
        recordRegionOpen(resolved);
        return true;
    }

    try {
        const res = await fetch(`/api/region/${resolved}/data`);
        if (res.ok) {
            const data = await res.json();
            if (data && data.status === 'ok') {
                applyRegionDataset(data);
                recordRegionOpen(resolved);
                return true;
            }
        }
    } catch (e) {
        console.warn('API /api/region/ data недоступен, выполняем локальный fallback', e);
    }

        if (currentFile && currentFile !== targetMapFile && !currentFile.includes(resolved)) {
        const search = window.location.search;
        window.location.href = `${targetMapFile}${search}`;
        return true;
    }
    return false;
}

function applyRegionDataset(data) {
    if (!data) return;
    if (data.bounds) window._dynamicBounds = data.bounds;
    if (data.districts) window._dynamicDistricts = data.districts;
    if (data.centers) window._dynamicCenters = data.centers;
    if (data.neighbors) window._dynamicNeighbors = data.neighbors;
    if (data.rivers) window._dynamicRivers = data.rivers;
    if (data.puzzle_data) {
        window._dynamicPuzzleData = data.puzzle_data;
        window._puzzleDataRegion = resolveRegionKey(data.region);
    }
    if (data.outline_geojson) window._dynamicOutline = data.outline_geojson;

    const map = getMapObject();
    if (!map) return;

    if (window._dynamicBounds) {
        try {
            map.fitBounds(window._dynamicBounds, { padding: [20, 20] });
        } catch (e) {}
    }

        if (typeof L !== 'undefined' && data.puzzle_data && Array.isArray(data.puzzle_data)) {
        if (!window._dynamicRegionLayerGroup) {
            window._dynamicRegionLayerGroup = L.layerGroup().addTo(map);
        } else {
            window._dynamicRegionLayerGroup.clearLayers();
        }

        if (data.outline_geojson) {
            try {
                L.geoJSON(data.outline_geojson, {
                    style: {
                        color: '#3B82F6',
                        weight: 3,
                        opacity: 0.9,
                        fillColor: '#60A5FA',
                        fillOpacity: 0.05
                    }
                }).addTo(window._dynamicRegionLayerGroup);
            } catch (e) {}
        }

        data.puzzle_data.forEach(item => {
            if (item && item.geojson) {
                try {
                    const l = L.geoJSON(item.geojson, {
                        style: {
                            color: '#2E8B57',
                            weight: 2,
                            fillColor: '#90EE90',
                            fillOpacity: 0.25,
                            dashArray: '5, 5'
                        }
                    });
                    l.eachLayer(subLayer => {
                        subLayer.feature = {
                            type: 'Feature',
                            properties: {
                                is_district_layer: 1,
                                display_name: item.name,
                                NAME_RU: item.name,
                                NAME_1: item.name,
                                NAME: item.name
                            },
                            geometry: item.geojson
                        };
                        subLayer.on('click', () => {
                            if (currentQuiz === null) {
                                showDistrictInfoCard(item.name);
                            }
                        });
                    });
                    l.addTo(window._dynamicRegionLayerGroup);
                } catch (e) {}
            }
        });
    }
}

function ensureExamKioskTopBar(opts = {}) {
    const student = getCurrentStudentInfo();
    const groupName = opts.groupName || currentSyncGroupName || (student ? student.group : '') || 'ВКР ЮФУ';
    const studentName = (student && student.name) ? student.name : 'Студент';

        const oldBar = document.getElementById('exam-kiosk-top-bar');
    if (oldBar) oldBar.remove();

    const oldBanner = document.getElementById('sync-exam-top-banner');
    if (oldBanner) oldBanner.style.display = 'none';

        let sidebarHeader = document.getElementById('exam-sidebar-header');
    if (!sidebarHeader) {
        const quizControls = document.getElementById('quiz-controls');
        if (quizControls) {
            sidebarHeader = document.createElement('div');
            sidebarHeader.id = 'exam-sidebar-header';
            sidebarHeader.className = 'exam-sidebar-bar';
            quizControls.prepend(sidebarHeader);
        }
    }

    const safeSec = Math.max(0, examTimeRemaining);
    const mins = Math.floor(safeSec / 60);
    const secs = safeSec % 60;
    const timeStr = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

    if (sidebarHeader) {
        sidebarHeader.innerHTML = `
            <div class="exam-sidebar-top">
                <div class="exam-sidebar-status">
                    <span class="exam-sidebar-dot"></span>
                    <span class="exam-sidebar-title">🛡️ ЭКЗАМЕН • ANTI-CHEAT</span>
                </div>
                <div class="exam-sidebar-timer-box">
                    <span style="font-size: 13px;">⏳</span>
                    <span id="exam-sidebar-timer" class="exam-sidebar-timer-text">${timeStr}</span>
                </div>
            </div>
            <div class="exam-sidebar-meta">
                <div class="exam-sidebar-student">Студент: <b id="exam-sidebar-student-name">${escapeHtml(studentName)}</b></div>
                <div class="exam-sidebar-group">Группа: <b id="exam-sidebar-group-name">${escapeHtml(groupName)}</b></div>
            </div>
            <div class="timer-track" style="margin-top: 8px;">
                <div id="timer-bar"></div>
            </div>
        `;
        sidebarHeader.style.display = 'block';
    }

    _cachedTimerElements = null;
}

function removeExamKioskTopBar() {
    const oldBar = document.getElementById('exam-kiosk-top-bar');
    if (oldBar) oldBar.remove();

    const sidebarHeader = document.getElementById('exam-sidebar-header');
    if (sidebarHeader) sidebarHeader.style.display = 'none';

    const oldBanner = document.getElementById('sync-exam-top-banner');
    if (oldBanner) oldBanner.style.display = 'none';

    _cachedTimerElements = null;
}

async function initExamMode(options = {}) {
    currentSessionMistakes = [];
    currentSessionMistakesDetails = [];
    initServerRegionContext();
    const urlParams = new URLSearchParams(window.location.search);

    const regionParam = options.region || options.regionKey || options.regionName || options.region_name || 
                        urlParams.get('region') || urlParams.get('map') || 
                        (window.SERVER_REGION_CONTEXT && (window.SERVER_REGION_CONTEXT.region || window.SERVER_REGION_CONTEXT.title)) ||
                        (typeof document !== 'undefined' && document.body && document.body.dataset && document.body.dataset.region) ||
                        (options.session && (options.session.regionName || options.session.region_name || options.session.mapUrl || options.session.map_url)) ||
                        window.currentRegionKey ||
                        '';

    const targetRegion = resolveRegionKey(regionParam);
    window.currentRegionKey = targetRegion;

    const mode = options.mode || options.category || urlParams.get('mode') || 'mixed';
    const count = options.count || parseInt(urlParams.get('limit') || '15', 10);
    const timeLimit = options.timeLimit || parseInt(urlParams.get('time') || '10', 10);
    const sessionId = options.sessionId || urlParams.get('session_id') || '';
    const groupName = options.groupName || (options.session && (options.session.group_name || options.session.groupName)) || urlParams.get('group') || '';

    if (targetRegion) {
        await loadRegionData(targetRegion);
    }

    document.body.classList.add('exam-mode');
    ensureExamKioskTopBar({
        region: targetRegion,
        groupName: groupName,
        timeLimit: timeLimit,
        category: mode
    });

    startSelectedTestMode(mode, {
        isExam: true,
        count: count,
        timeLimit: timeLimit,
        sessionId: sessionId,
        groupName: groupName,
        region: targetRegion
    });
}
window.initExamMode = initExamMode;

function getMapObject() {
    if (window._leaflet_map) return window._leaflet_map;
    for (let key in window) {
        if (window[key] && window[key]._layers && typeof window[key].eachLayer === 'function') {
            window._leaflet_map = window[key];
            return window._leaflet_map;
        }
    }
    return null;
}

function setBasemapVisible(isVisible) {
    const tilePane = document.querySelector('.leaflet-tile-pane');
    if (tilePane) {
        tilePane.style.visibility = isVisible ? 'visible' : 'hidden';
    }
}

function togglePanelCollapse() {
    const panel = document.getElementById('quiz-controls');
    const btn = document.getElementById('panel-collapse-btn');
    if (!panel) return;
    const isCollapsed = panel.classList.toggle('collapsed');
    document.body.classList.toggle('ui-collapsed', isCollapsed);
    if (btn) {
        btn.setAttribute('aria-expanded', (!isCollapsed).toString());
        btn.title = isCollapsed ? 'Развернуть панель атласа' : 'Свернуть панель к карте';
    }
    // Триггерим ресайз Leaflet чтобы контролы встали правильно
    const map = getMapObject();
    if (map) setTimeout(() => map.invalidateSize(), 320);
}

// Инициализация свайпа по ручке и заголовку
function setupMobileBottomSheetSwipe() {
    const panel = document.getElementById('quiz-controls');
    const header = panel ? panel.querySelector('.panel-header') : null;
    if (!panel || !header) return;
    if (header._swipeBound) return;
    header._swipeBound = true;

    let startY = 0;
    let startTime = 0;
    let isDragging = false;

    function onDown(e) {
        if (window.innerWidth > 1023) return;
        const touch = e.touches ? e.touches[0] : e;
        startY = touch.clientY;
        startTime = Date.now();
        isDragging = true;
    }

    function onMove(e) {
        if (!isDragging) return;
        const touch = e.touches ? e.touches[0] : e;
        const dy = touch.clientY - startY;
        if (Math.abs(dy) > 10 && e.cancelable) {
            e.preventDefault();
        }
    }

    function onUp(e) {
        if (!isDragging) return;
        isDragging = false;
        const touch = e.changedTouches ? e.changedTouches[0] : e;
        const dy = touch.clientY - startY;
        const dt = Date.now() - startTime;
        // Порог: свайп > 40px или быстрый flick (>0.5px/ms)
        const isFastFlick = dt < 300 && Math.abs(dy) > 30;
        if (dy < -40 || (isFastFlick && dy < 0)) {
            panel.classList.remove('collapsed');
            document.body.classList.remove('ui-collapsed');
        } else if (dy > 40 || (isFastFlick && dy > 0)) {
            panel.classList.add('collapsed');
            document.body.classList.add('ui-collapsed');
        }
        const map = getMapObject();
        if (map) setTimeout(() => map.invalidateSize(), 320);
    }

    header.addEventListener('touchstart', onDown, { passive: true });
    header.addEventListener('touchmove', onMove, { passive: false });
    header.addEventListener('touchend', onUp, { passive: true });
    header.addEventListener('mousedown', onDown);
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
}
window.setupMobileBottomSheetSwipe = setupMobileBottomSheetSwipe;
window.togglePanelCollapse = togglePanelCollapse;

function toggleMobileMenu() {
    const overlay = document.getElementById('mobile-nav-overlay');
    if (!overlay) return;
    
    const isActive = overlay.classList.contains('active');
    
    if (isActive) {
        overlay.classList.remove('active');
        setTimeout(() => { overlay.style.display = 'none'; }, 300);
    } else {
        // Синхронизируем данные профиля перед открытием
        const student = getCurrentStudentInfo();
        const profileBox = document.getElementById('mobile-nav-profile-container');
        const authBtn = document.getElementById('mobile-nav-auth-btn');
        
        if (student) {
            if (profileBox) {
                profileBox.style.display = 'flex';
                const nameEl = document.getElementById('mobile-nav-name');
                const groupEl = document.getElementById('mobile-nav-group');
                if (nameEl) nameEl.textContent = student.name;
                if (groupEl) groupEl.textContent = student.group;
            }
            if (authBtn) authBtn.style.display = 'none';
        } else {
            if (profileBox) profileBox.style.display = 'none';
            if (authBtn) authBtn.style.display = 'flex';
        }

        overlay.style.display = 'flex';
        // Небольшая задержка для срабатывания CSS transition
        requestAnimationFrame(() => {
            overlay.classList.add('active');
        });
    }
}
window.toggleMobileMenu = toggleMobileMenu;

function clearMarkers() {
    if (clickMarker) { try { clickMarker.remove(); } catch(e) {} clickMarker = null; }
    if (resultMarker) { try { resultMarker.remove(); } catch(e) {} resultMarker = null; }
    if (resultLine) { try { resultLine.remove(); } catch(e) {} resultLine = null; }
    if (typeof studyCenterMarker !== 'undefined' && studyCenterMarker) { 
        try { studyCenterMarker.remove(); } catch(e) {} 
        studyCenterMarker = null; 
    }
}

function resetActiveHighlight(hideRiverCompletely = false) {
    if (highlightedDistrictLayer) {
        try {
            highlightedDistrictLayer.setStyle({
                color: '#2E8B57',
                weight: 2,
                fillColor: '#90EE90',
                fillOpacity: 0.25,
                dashArray: '5, 5'
            });
        } catch(e) {}
        highlightedDistrictLayer = null;
    }

    if (highlightedRiverLayers && highlightedRiverLayers.length > 0) {
        highlightedRiverLayers.forEach(layer => {
            try {
                if (hideRiverCompletely) {
                    layer.setStyle({ color: 'transparent', weight: 0, opacity: 0 });
                } else {
                    layer.setStyle({ color: '#0284C7', weight: 2.5, opacity: 0.9 });
                }
            } catch(e) {}
        });
        highlightedRiverLayers = [];
    }
}

function restoreAllRiverStyles() {
    const map = getMapObject();
    if (!map) return;
    map.eachLayer(function(layer) {
        if (layer.feature && layer.feature.geometry && (layer.feature.geometry.type === 'LineString' || layer.feature.geometry.type === 'MultiLineString')) {
            try { layer.setStyle({ color: '#0284C7', weight: 2.5, opacity: 0.9 }); } catch(e) {}
        }
    });
}

function resetMapView() {
    const map = getMapObject();
    if (map) {
        const bounds = getRegionBoundsData() || (typeof REGION_BOUNDS !== 'undefined' ? REGION_BOUNDS : null);
        if (bounds) {
            try {
                map.fitBounds(bounds, {padding: [15, 15]});
                return;
            } catch(e) {}
        }
        if (window.serverMapCenter && window.serverMapZoom) {
            try {
                map.setView(window.serverMapCenter, window.serverMapZoom);
                return;
            } catch(e) {}
        }
    }
}

function setQuizLayers(quizMode) {
    try {
        const layers = document.querySelectorAll('.leaflet-control-layers-overlays label');
        layers.forEach(label => {
            const text = label.textContent.trim();
            const input = label.querySelector('input[type="checkbox"]');
            if (!input) return;

            if (quizMode === 'center') {
                if (text.includes('Реки') || text.includes('Водоемы')) { if (input.checked) input.click(); }
                if (text.includes('Районы') || text.includes('Райцентры') || text.includes('Территории') || text.includes('Центры')) { if (!input.checked) input.click(); }
            } else if (quizMode === 'district' || quizMode === 'neighbor' || quizMode === 'study_districts') {
                if (text.includes('Реки') || text.includes('Водоемы')) { if (input.checked) input.click(); }
                if (text.includes('Районы') || text.includes('Райцентры') || text.includes('Территории') || text.includes('Центры')) { if (!input.checked) input.click(); }
            } else if (quizMode === 'river' || quizMode === 'study_rivers') {
                if (text.includes('Районы') || text.includes('Райцентры') || text.includes('Территории') || text.includes('Центры')) { if (!input.checked) input.click(); }
                if (text.includes('Реки') || text.includes('Водоемы')) { if (!input.checked) input.click(); }
            } else if (quizMode === 'study_centers') {
                if (text.includes('Реки') || text.includes('Водоемы')) { if (input.checked) input.click(); }
                if (text.includes('Райцентры') || text.includes('Районы') || text.includes('Территории') || text.includes('Центры')) { if (!input.checked) input.click(); }
            } else {
                if (!input.checked) input.click();
            }
        });
    } catch(e) {}
}

function restoreAllLayers() {
    setQuizLayers('normal');
    restoreAllRiverStyles();
}

function disablePopups() {
    if (popupsDisabled) return;
    const style = document.createElement('style');
    style.id = 'disable-popups-style';
    style.textContent = '.leaflet-popup, .leaflet-tooltip { display: none !important; }';
    document.head.appendChild(style);
    popupsDisabled = true;
}

function enablePopups() {
    const style = document.getElementById('disable-popups-style');
    if (style) style.remove();
    popupsDisabled = false;
}

function toggleTimer() {
    const checkbox = document.getElementById('timer-toggle');
    if (checkbox) timerEnabled = checkbox.checked;
}

function startTimer() {
    stopTimer();
    if (isExamMode || !timerEnabled) {
        return;
    }
    timeLeft = QUESTION_TIME_LIMIT;
    updateTimerDisplay();

    questionTimer = setInterval(() => {
        timeLeft--;
        updateTimerDisplay();
        if (timeLeft <= 0) {
            stopTimer();
            handleTimeout();
        }
    }, 1000);
}

function stopTimer() {
    if (questionTimer) {
        clearInterval(questionTimer);
        questionTimer = null;
    }
}

function ensureExamProctorWidgetDOM() {
    // Устаревший виджет #timer-bar-container удален, таймер и Anti-Cheat объединены в #exam-sidebar-header
}

function showExamTimeoutBanner() {
    let banner = document.getElementById('exam-timeout-notification');
    if (!banner) {
        banner = document.createElement('div');
        banner.id = 'exam-timeout-notification';
        banner.style.cssText = 'position:fixed; top:20px; left:50%; transform:translateX(-50%); background:linear-gradient(135deg, #7F1D1D 0%, #991B1B 100%); color:#FFFFFF; padding:12px 24px; border-radius:12px; font-weight:700; font-size:13.5px; box-shadow:0 12px 32px rgba(0,0,0,0.45); z-index:100002; display:flex; align-items:center; gap:10px; border:1px solid #F87171; animation:slideDownToast 0.3s ease;';
        banner.innerHTML = '<span style="font-size:20px;">⏰</span><span>Время контрольной работы истекло! Ваши ответы зафиксированы и сохранены.</span>';
        document.body.appendChild(banner);
        setTimeout(() => { if (banner) banner.remove(); }, 6000);
    }
}

function startGlobalExamTimer() {
    stopTimer();
    stopGlobalExamTimer();

    ensureExamKioskTopBar();

    // Фиксация абсолютной метки завершения для защиты от засыпания вкладки
    window.examTimerEndTime = Date.now() + (Math.max(1, examTimeRemaining) * 1000);

    updateGlobalExamTimerDisplay();

    examGlobalTimer = setInterval(() => {
        const now = Date.now();
        examTimeRemaining = Math.max(0, Math.round((window.examTimerEndTime - now) / 1000));

        updateGlobalExamTimerDisplay();

        if (examTimeRemaining <= 0) {
            stopGlobalExamTimer();
            handleExamTimeout();
        }
    }, 1000);
}

let _cachedTimerElements = null;
let _prevTimerStr = '';
let _prevStatusText = '';
let _prevTimerPercent = -1;

function resetTimerDOMCache() {
    _cachedTimerElements = null;
    _prevTimerStr = '';
    _prevStatusText = '';
    _prevTimerPercent = -1;
}

function stopGlobalExamTimer() {
    if (examGlobalTimer) {
        clearInterval(examGlobalTimer);
        examGlobalTimer = null;
    }
    resetTimerDOMCache();
}

function updateGlobalExamTimerDisplay() {
    if (!_cachedTimerElements) {
        _cachedTimerElements = {
            timerBar: document.getElementById('timer-bar'),
            sidebarTimer: document.getElementById('exam-sidebar-timer'),
            kioskTimer: document.getElementById('kiosk-timer-display')
        };
    }
    const els = _cachedTimerElements;

    const safeSec = Math.max(0, examTimeRemaining);
    const mins = Math.floor(safeSec / 60);
    const secs = safeSec % 60;
    const timeStr = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

    if (timeStr !== _prevTimerStr) {
        _prevTimerStr = timeStr;
        const kColor = safeSec < 60 ? '#EF4444' : (safeSec < 180 ? '#F59E0B' : '#FBBF24');

        const activeTimer = els.sidebarTimer || document.getElementById('exam-sidebar-timer') || els.kioskTimer;
        if (activeTimer) {
            activeTimer.textContent = timeStr;
            if (activeTimer.style.color !== kColor) activeTimer.style.color = kColor;
        }
    }

    const timerBar = els.timerBar || document.getElementById('timer-bar');
    if (timerBar) {
        const totalSec = Math.max(1, examTimeLimitMinutes * 60);
        const percent = Math.min(100, Math.max(0, Math.round((safeSec / totalSec) * 100)));
        if (percent !== _prevTimerPercent) {
            _prevTimerPercent = percent;
            timerBar.style.width = percent + '%';
            if (percent > 40) {
                timerBar.style.background = 'linear-gradient(90deg, #8B5CF6, #38BDF8)';
                timerBar.style.boxShadow = '0 0 8px rgba(56, 189, 248, 0.4)';
            } else if (percent > 20) {
                timerBar.style.background = 'linear-gradient(90deg, #F59E0B, #FBBF24)';
                timerBar.style.boxShadow = '0 0 8px rgba(245, 158, 11, 0.4)';
            } else {
                timerBar.style.background = 'linear-gradient(90deg, #DC2626, #EF4444)';
                timerBar.style.boxShadow = '0 0 10px rgba(239, 68, 68, 0.7)';
            }
        }
    }
}

function handleExamTimeout() {
    stopGlobalExamTimer();
    stopTimer();

    finishExamEarly(true);

    showExamTimeoutBanner();
}

function enableAntiCheat() {
    antiCheatActive = true;
    document.addEventListener('visibilitychange', handleExamVisibilityChange);
    window.addEventListener('blur', handleExamWindowBlur);
}

function disableAntiCheat() {
    antiCheatActive = false;
    document.removeEventListener('visibilitychange', handleExamVisibilityChange);
    window.removeEventListener('blur', handleExamWindowBlur);
}

function handleExamVisibilityChange() {
    if (!isExamMode || !antiCheatActive) return;
    if (document.hidden) {
        triggerAntiCheatViolation();
    }
}

function handleExamWindowBlur() {
    if (!isExamMode || !antiCheatActive) return;
    if (document.hidden) {
        triggerAntiCheatViolation();
    }
}

function triggerAntiCheatViolation() {
    if (!isExamMode || !antiCheatActive || blurCooldown) return;
    blurCooldown = true;
    setTimeout(() => { blurCooldown = false; }, 2000);

    examCheatingViolations++;

    if (examCheatingViolations === 1) {
        examStatus = 'warning';
        showAntiCheatModal(
            "⚠️ ВНИМАНИЕ: Нарушение регламента!",
            "Зафиксирован уход с вкладки тестирования! Во время контрольной работы переключение на другие вкладки браузера и сторонние программы <b>строго запрещено</b> регламентом Института наук о Земле ЮФУ.<br><br><span style='color:#DC2626; font-weight:700;'>Это ваше первое предупреждение.</span> При повторном переключении попытка будет аннулирована с отметкой о нарушении в ведомости преподавателя.",
            false
        );
    } else if (examCheatingViolations >= 2) {
        examStatus = 'cheating_detected';
        showAntiCheatModal(
            "🚨 ПОДОЗРЕНИЕ НА СПИСЫВАНИЕ!",
            "Зафиксировано <b>повторное переключение вкладок</b>! Контрольная работа принудительно прекращена.<br><br>В журнал преподавателя внесена запись: <b style='color:#DC2626;'>«Подозрение на списывание (нарушение фокуса)»</b>.",
            true
        );
    }
}

function showAntiCheatModal(title, message, isFatal) {
    const modal = document.getElementById('anticheat-modal');
    const titleEl = document.getElementById('anticheat-title');
    const bodyEl = document.getElementById('anticheat-body');
    const btnEl = document.getElementById('anticheat-confirm-btn');

    if (titleEl) titleEl.innerHTML = title;
    if (bodyEl) bodyEl.innerHTML = message;

    if (btnEl) {
        if (isFatal) {
            btnEl.textContent = 'Завершить попытку и зафиксировать результат';
            btnEl.className = 'btn btn-danger';
            btnEl.onclick = () => {
                if (modal) modal.style.display = 'none';
                finishExamEarly(false);
            };
        } else {
            btnEl.textContent = 'Я понимаю, вернуться к контрольной';
            btnEl.className = 'btn btn-warning';
            btnEl.onclick = () => {
                if (modal) modal.style.display = 'none';
            };
        }
    }
    if (modal) modal.style.display = 'flex';
}

function finishExamEarly(isTimeout = false) {
    if (examStatus !== 'cheating_detected') {
        examStatus = isTimeout ? 'timeout' : 'early_finish';
    }
    stopGlobalExamTimer();
    disableAntiCheat();
    document.body.classList.remove('exam-mode');
    removeExamKioskTopBar();
    showResults();
}

function updateTimerDisplay() {
    ensureExamProctorWidgetDOM();
    const timerText = document.getElementById('timer-text');
    const timerBar = document.getElementById('timer-bar');
    const statusText = document.getElementById('exam-proctor-status-text');

    const safeSec = Math.max(0, timeLeft);
    const mins = Math.floor(safeSec / 60);
    const secs = safeSec % 60;
    const timeStr = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

    if (timerText) {
        timerText.textContent = timeStr;
        timerText.classList.add('exam-timer-display');
        timerText.style.color = safeSec <= 5 ? '#EF4444' : '#38BDF8';
    }
    if (statusText) {
        statusText.textContent = 'Таймер вопроса';
        statusText.style.color = '#CBD5E1';
    }
    if (timerBar) {
        const percent = Math.max(0, (safeSec / QUESTION_TIME_LIMIT) * 100);
        timerBar.style.width = `${percent}%`;
        timerBar.style.background = percent > 50 ? 'linear-gradient(90deg, #10B981, #34D399)' : percent > 25 ? 'linear-gradient(90deg, #F59E0B, #FBBF24)' : 'linear-gradient(90deg, #DC2626, #EF4444)';
        timerBar.style.boxShadow = percent <= 25 ? '0 0 8px rgba(239,68,68,0.5)' : 'none';
    }
}

function handleTimeout() {
    if (currentQuestion >= quizData.length) return;
    const question = quizData[currentQuestion];
    showFeedback('Время вышло!', 'error');

    const problematicName = question.correctAnswer || question.districtName || question.riverName || question.name;
    if (problematicName) {
        currentSessionMistakes.push(problematicName);
    }
    if (Array.isArray(currentSessionMistakesDetails)) {
        currentSessionMistakesDetails.push({
            type: question.type || 'district',
            targetName: problematicName,
            correctAnswer: question.correctAnswer || question.districtName || question.riverName || question.name,
            studentAnswer: 'Время вышло (без ответа)',
            questionText: question.text || question.prompt || '',
            questionIndex: currentQuestion + 1,
            districtName: question.districtName || question.correctAnswer || question.name,
            correctLat: question.lat,
            correctLon: question.lon
        });
    }

    if (question.type === 'district' || question.type === 'neighbor' || question.type === 'river') {
        document.querySelectorAll('.quiz-option').forEach(opt => {
            if (opt.textContent === question.correctAnswer) {
                opt.classList.add('correct');
            }
            opt.disabled = true;
        });
    } else if (question.type === 'center') {
        if (window._clickBlocker) {
            const map = getMapObject();
            try { map.removeLayer(window._clickBlocker); } catch(e) {}
            window._clickBlocker = null;
        }
    }

    setTimeout(() => {
        currentQuestion++;
        showQuestion();
    }, 1800);
}

function startStudyMode(category = 'districts') {
    studyCategory = category;
    currentQuiz = 'study';
    setBasemapVisible(true);
    closeInfoCard();
    clearMarkers();
    resetActiveHighlight();
    disablePopups();

    document.getElementById('normal-mode').style.display = 'none';
    document.getElementById('quiz-mode').style.display = 'none';
    document.getElementById('results-mode').style.display = 'none';
    document.getElementById('study-mode').style.display = 'block';

    updateStudyTabButtons();

    if (category === 'districts') {
        setQuizLayers('study_districts');
        studyQueue = [...getNeighborsData()];
    } else if (category === 'rivers') {
        setQuizLayers('study_rivers');
        restoreAllRiverStyles();
        studyQueue = [...getRiversData()];
    } else if (category === 'centers') {
        setQuizLayers('study_centers');
        studyQueue = [...getCentersData()];
    }

    shuffleArray(studyQueue);
    studyIndex = 0;
    renderStudyItem();
}

function updateStudyTabButtons() {
    const btns = ['districts', 'rivers', 'centers'];
    btns.forEach(b => {
        const el = document.getElementById(`study-tab-${b}`);
        if (el) {
            if (b === studyCategory) el.classList.add('active');
            else el.classList.remove('active');
        }
    });
}

function switchStudyCategory(category) {
    startStudyMode(category);
}

function renderStudyItem() {
    if (!studyQueue || studyQueue.length === 0) return;
    if (studyIndex < 0) studyIndex = 0;
    if (studyIndex >= studyQueue.length) studyIndex = studyQueue.length - 1;

    clearMarkers();
    resetActiveHighlight(studyCategory === 'rivers');

    const item = studyQueue[studyIndex];
    const counterEl = document.getElementById('study-counter-val');
    const contentEl = document.getElementById('study-content-box');
    if (counterEl) counterEl.textContent = `${studyIndex + 1} / ${studyQueue.length}`;

    if (!contentEl) return;

    if (studyCategory === 'districts') {
        const neighborsHtml = item.neighbors && item.neighbors.length > 0
            ? item.neighbors.map(n => `<span class="neighbor-tag" onclick="jumpToStudyItem('${escapeHtml(n)}')">${escapeHtml(n)}</span>`).join('')
            : '<span style="color: #94A3B8; font-size: 11px;">Нет смежных границ</span>';

        contentEl.innerHTML = `
            <h3 class="study-title">${escapeHtml(item.name)}</h3>
            <div class="info-row"><span>Центр:</span><strong>${escapeHtml(item.center || '—')}</strong></div>
            <div class="info-row"><span>Площадь:</span><strong>~${escapeHtml(item.area)} км²</strong></div>
            <div class="info-row"><span>Статистика:</span><strong>Нет проверенных данных</strong></div>
            <div style="margin-top: 8px;">
                <span style="color: #64748B; font-size: 11px; font-weight: 600;">Граничит:</span>
                <div style="margin-top: 4px; display: flex; flex-wrap: wrap;">${neighborsHtml}</div>
            </div>
        `;
        highlightDistrictOnMapByName(item.name);

    } else if (studyCategory === 'rivers') {
        contentEl.innerHTML = `
            <h3 class="study-title">Река ${escapeHtml(item.name)}</h3>
            <div class="info-row"><span>Тип:</span><strong>Водный объект / Водоток</strong></div>
            <div class="info-row"><span>Протяженность:</span><strong>~${escapeHtml(item.length)} км</strong></div>
            <div class="hint-small" style="margin-top: 8px;">Русло выделено красной линией на карте</div>
        `;
        highlightRiverOnMapByName(item.name);

    } else if (studyCategory === 'centers') {
        contentEl.innerHTML = `
            <h3 class="study-title">${escapeHtml(item.name)}</h3>
            <div class="info-row"><span>Статус:</span><strong>${escapeHtml(item.status || 'центр')}</strong></div>
            <div class="info-row"><span>Координаты:</span><strong>${escapeHtml(item.lat.toFixed(3))}°, ${escapeHtml(item.lon.toFixed(3))}°</strong></div>
            <div class="hint-small" style="margin-top: 8px;">Объект отмечен пульсирующим маркером</div>
        `;
        const map = getMapObject();
        if (map) {
            map.setView([item.lat, item.lon], 11);
            studyCenterMarker = L.circleMarker([item.lat, item.lon], {
                radius: 12,
                color: '#EF4444',
                fillColor: '#F59E0B',
                fillOpacity: 0.9,
                weight: 3
            }).addTo(map);
        }
    }
}

function nextStudyItem() {
    if (studyIndex < studyQueue.length - 1) {
        studyIndex++;
        renderStudyItem();
    } else {
        alert('🎉 Вы просмотрели все объекты в этой категории!');
    }
}

function prevStudyItem() {
    if (studyIndex > 0) {
        studyIndex--;
        renderStudyItem();
    }
}

function randomStudyItem() {
    studyIndex = Math.floor(Math.random() * studyQueue.length);
    renderStudyItem();
}

function jumpToStudyItem(name) {
    const foundIdx = studyQueue.findIndex(d => d.name === name);
    if (foundIdx !== -1) {
        studyIndex = foundIdx;
        renderStudyItem();
    }
}

function exitStudyMode() {
    setBasemapVisible(true);
    clearMarkers();
    resetActiveHighlight(false);
    restoreAllLayers();
    enablePopups();
    resetMapView();
    currentQuiz = null;

    const sm = document.getElementById('study-mode');
    const nm = document.getElementById('normal-mode');
    if (sm) sm.style.display = 'none';
    if (nm) nm.style.display = 'block';
    setTimeout(setupDistrictClickListeners, 300);
}

function openExamModal(preselectedCategory) {
    const m = document.getElementById('exam-setup-modal');
    if (m) {
        if (preselectedCategory) {
            const catSelect = document.getElementById('exam-category-select');
            if (catSelect) {
                const norm = String(preselectedCategory).toLowerCase();
                if (norm === 'rivers' || norm === 'river' || norm.includes('гидрограф') || norm.includes('рек')) {
                    catSelect.value = 'rivers';
                } else if (norm === 'districts' || norm === 'district' || norm.includes('номенклатур') || norm.includes('территори')) {
                    catSelect.value = 'districts';
                } else if (norm === 'puzzle' || norm.includes('пазл')) {
                    catSelect.value = 'puzzle';
                } else if (norm === 'centers' || norm === 'center' || norm.includes('центр')) {
                    catSelect.value = 'centers';
                } else if (norm === 'neighbors' || norm === 'neighbor' || norm.includes('сосед') || norm.includes('тополог')) {
                    catSelect.value = 'neighbors';
                } else {
                    catSelect.value = preselectedCategory;
                }
            }
        }
        m.style.display = 'flex';
    }
}

function closeExamModal() {
    const m = document.getElementById('exam-setup-modal');
    if (m) m.style.display = 'none';
}

var _adaptiveData = null;
var _adaptivePools = null;
var _isAdaptiveQuiz = false;

async function openAdaptiveModal() {
    const m = document.getElementById('adaptive-modal');
    if (!m) return;
    m.style.display = 'flex';

    const loadingState = document.getElementById('adaptive-loading-state');
    const contentState = document.getElementById('adaptive-content-state');
    if (loadingState) loadingState.style.display = 'block';
    if (contentState) contentState.style.display = 'none';

    const student = getCurrentStudentInfo();
    if (!student || !student.email) {
        if (contentState) {
            contentState.innerHTML = `
                <div style="text-align: center; padding: 12px;">
                    <div style="font-size: 32px; margin-bottom: 8px;">⚠️</div>
                    <div style="font-size: 13px; color: #92400E; font-weight: 600; margin-bottom: 4px;">
                        Нужно войти в аккаунт
                    </div>
                    <div style="font-size: 11.5px; color: #64748B;">
                        Адаптив работает только для авторизованных студентов
                    </div>
                </div>
            `;
        }
        if (loadingState) loadingState.style.display = 'none';
        if (contentState) contentState.style.display = 'block';
        return;
    }

    try {
        const res = await fetch(`/api/student/heatmap?email=${encodeURIComponent(student.email)}`);
        if (!res.ok) throw new Error('HTTP ' + res.status);
        _adaptiveData = await res.json();
        renderAdaptivePreview(_adaptiveData, student);
    } catch (e) {
        if (contentState) {
            contentState.innerHTML = `
                <div style="text-align: center; padding: 12px;">
                    <div style="font-size: 32px; margin-bottom: 8px;">📭</div>
                    <div style="font-size: 13px; color: #475569; font-weight: 600;">
                        Пока нет данных о ваших ошибках
                    </div>
                    <div style="font-size: 11.5px; color: #64748B; margin-top: 4px;">
                        Пройдите 1-2 обычных теста, чтобы адаптив начал работать
                    </div>
                </div>
            `;
        }
    } finally {
        if (loadingState) loadingState.style.display = 'none';
        if (contentState) contentState.style.display = 'block';
    }
}

function closeAdaptiveModal() {
    const m = document.getElementById('adaptive-modal');
    if (m) m.style.display = 'none';
}

function renderAdaptivePreview(data, student) {
    const byObject = data.by_object || {};
    const totalTests = data.total_tests || 0;
    const objectsCount = Object.keys(byObject).length;

    // Строим пулы
    const weak = [];
    const medium = [];
    const strong = [];

    Object.entries(byObject).forEach(([name, obj]) => {
        if (obj.type && obj.type !== 'district') return; // фильтр по районам
        const acc = obj.accuracy || 0;
        const entry = { name: name, accuracy: acc, errors: obj.errors || 0 };
        if (acc < 60) weak.push(entry);
        else if (acc < 85) medium.push(entry);
        else strong.push(entry);
    });

    // Сортируем weak по возрастанию accuracy (самые плохие — первыми)
    weak.sort((a, b) => a.accuracy - b.accuracy);

    const content = document.getElementById('adaptive-content-state');
    if (!content) return;

    if (totalTests === 0 || objectsCount === 0) {
        content.innerHTML = `
            <div style="text-align: center; padding: 8px;">
                <div style="font-size: 28px; margin-bottom: 8px;">📊</div>
                <div style="font-size: 13px; color: #475569; font-weight: 600; margin-bottom: 4px;">
                    У вас пока нет истории ответов
                </div>
                <div style="font-size: 11.5px; color: #64748B; line-height: 1.5;">
                    Первый адаптивный тест будет обычным (все объекты равновероятно).
                    После него алгоритм запомнит ваши ошибки и начнёт адаптироваться.
                </div>
            </div>
        `;
        return;
    }

    const top3Weak = weak.slice(0, 3).map(w => 
        `<span style="display:inline-block;background:#FEE2E2;color:#991B1B;padding:2px 8px;border-radius:6px;font-size:11px;font-weight:700;margin:2px 4px 2px 0;border:1px solid #FCA5A5;">${escapeHtml(w.name)}</span>`
    ).join('');

    content.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
            <div style="font-size: 13px; font-weight: 700; color: #0F172A;">
                🎯 Ваши приоритеты
            </div>
            <div style="font-size: 11px; color: #64748B;">
                ${totalTests} тестов • ${objectsCount} объектов
            </div>
        </div>

        <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 12px;">
            <div style="background: #FEE2E2; border: 1px solid #FCA5A5; border-radius: 8px; padding: 8px; text-align: center;">
                <div style="font-size: 18px; font-weight: 800; color: #991B1B;">${weak.length}</div>
                <div style="font-size: 10px; color: #7F1D1D; font-weight: 600; margin-top: 2px;">слабых</div>
            </div>
            <div style="background: #FEF3C7; border: 1px solid #FDE68A; border-radius: 8px; padding: 8px; text-align: center;">
                <div style="font-size: 18px; font-weight: 800; color: #92400E;">${medium.length}</div>
                <div style="font-size: 10px; color: #78350F; font-weight: 600; margin-top: 2px;">в процессе</div>
            </div>
            <div style="background: #DCFCE7; border: 1px solid #BBF7D0; border-radius: 8px; padding: 8px; text-align: center;">
                <div style="font-size: 18px; font-weight: 800; color: #166534;">${strong.length}</div>
                <div style="font-size: 10px; color: #14532D; font-weight: 600; margin-top: 2px;">освоено</div>
            </div>
        </div>

        ${weak.length > 0 ? `
            <div style="font-size: 11px; color: #64748B; margin-bottom: 4px;">
                Топ проблемных объектов:
            </div>
            <div style="margin-bottom: 8px;">${top3Weak}</div>
        ` : ''}

        <div style="background: rgba(37,99,235,0.08); border: 1px solid rgba(37,99,235,0.2); border-radius: 8px; padding: 8px 10px; font-size: 11px; color: #1E40AF; line-height: 1.4;">
            💡 <b>60%</b> вопросов — на слабые объекты, <b>30%</b> — на средние, <b>10%</b> — на освоенные (для закрепления).
        </div>
    `;
}

async function startAdaptiveTest() {
    const student = getCurrentStudentInfo();
    if (!student || !student.email) {
        alert('Войдите в аккаунт');
        return;
    }

    const typeSelect = document.getElementById('adaptive-type-select');
    const countSelect = document.getElementById('adaptive-count-select');
    const quizType = typeSelect ? typeSelect.value : 'district';
    const count = countSelect ? parseInt(countSelect.value, 10) : 15;

    closeAdaptiveModal();

    // Готовим пулы
    _isAdaptiveQuiz = true;
    _adaptivePools = buildAdaptivePools(_adaptiveData, quizType);

    // Вызываем существующую подготовку UI для типа
    prepareQuizUI(quizType, `🎯 Адаптивный: ${quizType === 'district' ? 'Силуэты' : quizType === 'center' ? 'Центры' : 'Реки'}`, 
                  quizType !== 'center', false);

    // Генерируем вопросы с приоритетом на weak
    generateAdaptiveQuestions(quizType, count);
}

function buildAdaptivePools(heatmapData, quizType) {
    const pools = { weak: [], medium: [], strong: [] };
    
    // Дефолтное распределение 60/30/10
    const byObject = (heatmapData && heatmapData.by_object) || {};
    
    // Группируем по accuracy
    const allObjects = {};
    Object.entries(byObject).forEach(([name, obj]) => {
        if (obj.type && obj.type !== quizType) return;
        allObjects[name] = obj.accuracy || 0;
    });

    // Собираем полный список доступных объектов для типа
    let fullList = [];
    if (quizType === 'district') {
        fullList = (getDistrictsData() || []).map(d => d.name).filter(Boolean);
    } else if (quizType === 'center') {
        fullList = (getCentersData() || []).map(c => c.name).filter(Boolean);
    } else if (quizType === 'river') {
        fullList = (getRiversData() || []).map(r => r.name).filter(Boolean);
    }

    // Распихиваем по пулам
    fullList.forEach(name => {
        const acc = name in allObjects ? allObjects[name] : 100; // не встречался — считаем освоенным
        if (acc < 60) pools.weak.push(name);
        else if (acc < 85) pools.medium.push(name);
        else pools.strong.push(name);
    });

    // Если weak пуст — добавляем из medium половину
    if (pools.weak.length === 0 && pools.medium.length > 0) {
        const half = Math.floor(pools.medium.length / 2);
        pools.weak = pools.medium.slice(0, half);
        pools.medium = pools.medium.slice(half);
    }

    // Если всё ещё пусто — берём strong как fallback
    if (pools.weak.length === 0 && pools.strong.length > 0) {
        const quarter = Math.ceil(pools.strong.length / 4);
        pools.weak = pools.strong.slice(0, quarter);
    }

    return pools;
}

function generateAdaptiveQuestions(quizType, count) {
    quizData = [];
    currentQuestion = 0;
    score = 0;
    maxPossibleScore = 0;

    const pools = _adaptivePools || { weak: [], medium: [], strong: [] };
    const totalAvailable = pools.weak.length + pools.medium.length + pools.strong.length;

    if (totalAvailable < 2) {
        alert('Недостаточно данных для адаптивного теста');
        _isAdaptiveQuiz = false;
        exitQuizDirectly();
        return;
    }

    // Вычисляем целевое количество из каждого пула
    let targetWeak = Math.round(count * 0.6);
    let targetMedium = Math.round(count * 0.3);
    let targetStrong = count - targetWeak - targetMedium;

    // Корректируем если пул меньше цели
    if (pools.weak.length < targetWeak) {
        const diff = targetWeak - pools.weak.length;
        targetWeak = pools.weak.length;
        targetMedium += Math.ceil(diff * 0.75);
        targetStrong += Math.floor(diff * 0.25);
    }
    if (pools.medium.length < targetMedium) {
        const diff = targetMedium - pools.medium.length;
        targetMedium = pools.medium.length;
        targetStrong += diff;
    }
    if (pools.strong.length < targetStrong) {
        targetStrong = pools.strong.length;
    }

    // Добираем недостающее из weak/medium если total < count
    let shortfall = count - (targetWeak + targetMedium + targetStrong);
    while (shortfall > 0 && (pools.weak.length > targetWeak || pools.medium.length > targetMedium)) {
        if (pools.weak.length > targetWeak) { targetWeak++; shortfall--; }
        else if (pools.medium.length > targetMedium) { targetMedium++; shortfall--; }
    }

    // Функция выбора объектов из пула
    function pickFromPool(pool, n) {
        const copy = [...pool];
        shuffleArray(copy);
        return copy.slice(0, n);
    }

    // Собираем выбранные имена
    const selectedNames = [
        ...pickFromPool(pools.weak, targetWeak),
        ...pickFromPool(pools.medium, targetMedium),
        ...pickFromPool(pools.strong, targetStrong)
    ];

    // Перемешиваем итоговый порядок
    shuffleArray(selectedNames);

    // Генерируем вопросы по типу
    if (quizType === 'district') {
        const valid = (getDistrictsData() || []).filter(d => d.name && d.name.trim());
        selectedNames.forEach(name => {
            if (!valid.find(d => d.name === name)) return;
            const options = [name];
            while (options.length < 4 && options.length < valid.length) {
                const wrong = valid[Math.floor(Math.random() * valid.length)];
                if (!options.includes(wrong.name)) options.push(wrong.name);
            }
            shuffleArray(options);
            quizData.push({
                type: 'district',
                correctAnswer: name,
                options: options,
                districtName: name
            });
            maxPossibleScore += 1;
        });
    } else if (quizType === 'center') {
        const valid = (getCentersData() || []).filter(c => c.name && c.name.trim());
        selectedNames.forEach(name => {
            const center = valid.find(c => c.name === name);
            if (!center) return;
            quizData.push({
                type: 'center',
                correctAnswer: name,
                correctLat: center.lat,
                correctLon: center.lon,
                centerName: name
            });
            maxPossibleScore += 3;
        });
    } else if (quizType === 'river') {
        const valid = (getRiversData() || []).filter(r => r.name && r.name.trim());
        selectedNames.forEach(name => {
            if (!valid.find(r => r.name === name)) return;
            const options = [name];
            while (options.length < 4 && options.length < valid.length) {
                const wrong = valid[Math.floor(Math.random() * valid.length)];
                if (!options.includes(wrong.name)) options.push(wrong.name);
            }
            shuffleArray(options);
            quizData.push({
                type: 'river',
                correctAnswer: name,
                options: options,
                riverName: name
            });
            maxPossibleScore += 1;
        });
    }

    if (quizData.length === 0) {
        alert('Не удалось сгенерировать адаптивные вопросы');
        _isAdaptiveQuiz = false;
        exitQuizDirectly();
        return;
    }

    totalQuestions = quizData.length;
    showQuestion();
}

window.openAdaptiveModal = openAdaptiveModal;
window.closeAdaptiveModal = closeAdaptiveModal;
window.startAdaptiveTest = startAdaptiveTest;

function startExamFromModal() {
    const cat = document.getElementById('exam-category-select') ? document.getElementById('exam-category-select').value : 'mixed';
    const cnt = document.getElementById('exam-count-select') ? parseInt(document.getElementById('exam-count-select').value) : 15;
    const tme = document.getElementById('exam-time-select') ? parseInt(document.getElementById('exam-time-select').value) : 10;
    
    closeExamModal();
    startSelectedTestMode(cat, { isExam: true, count: cnt, timeLimit: tme });
}

function selectModeFromWelcome(mode) {
    closeWelcomeModal();
    startSelectedTestMode(mode, { isExam: false });
}

function startSelectedTestMode(mode = 'mixed', options = {}) {
    currentSessionMistakes = [];
    currentSessionMistakesDetails = [];
    const count = options.count || 15;
    const timeLimit = options.timeLimit || 10;
    const isExam = options.isExam !== undefined ? options.isExam : isExamMode;
    const normalized = String(mode).toLowerCase().trim();

    if (normalized === 'puzzle' || normalized.includes('пазл')) {
        if (isExam) {
            isExamMode = true;
            document.body.classList.add('exam-mode');
            ensureExamKioskTopBar({
                region: window.currentRegionKey || '',
                groupName: options.groupName || currentSyncGroupName,
                timeLimit: timeLimit,
                category: 'puzzle'
            });
        }
        startPuzzleMode();
    } else if (normalized === 'rivers' || normalized === 'river' || normalized.includes('гидрограф') || normalized.includes('рек')) {
        if (isExam) {
            startExamQuiz('rivers', count, timeLimit);
        } else {
            startRiverQuiz();
        }
    } else if (normalized === 'districts' || normalized === 'district' || normalized.includes('номенклатур') || normalized.includes('территори') || normalized.includes('силуэт')) {
        if (isExam) {
            startExamQuiz('districts', count, timeLimit);
        } else {
            startDistrictQuiz();
        }
    } else if (normalized === 'centers' || normalized === 'center' || normalized.includes('центр')) {
        if (isExam) {
            startExamQuiz('centers', count, timeLimit);
        } else {
            startCenterQuiz();
        }
    } else if (normalized === 'neighbors' || normalized === 'neighbor' || normalized.includes('сосед') || normalized.includes('тополог')) {
        if (isExam) {
            startExamQuiz('neighbors', count, timeLimit);
        } else {
            startNeighborQuiz();
        }
    } else if (normalized === 'study' || normalized.includes('обучен')) {
        startStudyMode(options.category || 'districts');
    } else {
        startExamQuiz('mixed', count, timeLimit);
    }
}

function startExamQuiz(category = 'mixed', count = 15, timeLimitMinutes = 10) {
    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) exitHeatmapMode();
    isExamMode = true;
    document.body.classList.add('exam-mode');
    ensureExamKioskTopBar({
        region: window.currentRegionKey || '',
        groupName: currentSyncGroupName,
        timeLimit: timeLimitMinutes,
        category: category
    });

    examCategory = category;
    examQuestionCount = count || 15;
    examTimeLimitMinutes = timeLimitMinutes || 10;
    // Строгий расчет: если экзамен синхронный, используется остаток абсолютного серверного времени
    if (currentSyncSessionId && typeof syncExamRemainingSec === 'number' && syncExamRemainingSec > 0) {
        examTimeRemaining = syncExamRemainingSec;
    } else {
        examTimeRemaining = examTimeLimitMinutes * 60;
    }
    ExamProctor.resetViolations(true);
    ExamProctor.status = 'passed';
    ExamProctor.token = '';
    currentQuiz = 'exam_' + category;
    totalQuestions = examQuestionCount;
    currentQuestion = 0;
    score = 0;
    quizStartTime = Date.now();

    closeInfoCard();
    clearMarkers();
    resetActiveHighlight();
    disablePopups();

    document.getElementById('normal-mode').style.display = 'none';
    document.getElementById('study-mode').style.display = 'none';
    document.getElementById('results-mode').style.display = 'none';
    document.getElementById('quiz-mode').style.display = 'block';

    const regName = getRegionName(window.currentRegionKey || '');
    const titles = {
        'mixed': `📝 Комплексный экзамен (${regName})`,
        'districts': `📝 Контрольная: Номенклатура (${regName})`,
        'rivers': `📝 Контрольная: Гидрография (${regName})`,
        'centers': `📝 Контрольная: Центры (${regName})`,
        'neighbors': `📝 Контрольная: Топология (${regName})`
    };
    document.getElementById('quiz-title').textContent = titles[category] || `📝 Контрольная работа (${regName})`;

    const hintBtn = document.getElementById('hint-button');
    if (hintBtn) hintBtn.style.display = 'none';

    if (category === 'districts' || category === 'neighbors') {
        setBasemapVisible(false);
        setQuizLayers('district');
    } else if (category === 'rivers') {
        setBasemapVisible(true);
        restoreAllRiverStyles();
        setQuizLayers('river');
    } else if (category === 'centers') {
        setBasemapVisible(true);
        setQuizLayers('center');
    } else {
        setBasemapVisible(true);
        setQuizLayers('normal');
    }

    enableAntiCheat();
    startGlobalExamTimer();
    generateExamQuestions(category, examQuestionCount);
}

function generateExamQuestions(category, count) {
    quizData = [];
    currentQuestion = 0;
    score = 0;
    maxPossibleScore = 0;

    if (category === 'districts') {
        const valid = (getDistrictsData() || []).filter(d => d.name && d.name.trim() !== '');
        if (valid.length < 2) {
            alert('Недостаточно данных для вопросов по территориям.');
            exitQuizDirectly();
            return;
        }
        for (let i = 0; i < count; i++) {
            const correct = valid[Math.floor(Math.random() * valid.length)];
            const options = [correct.name];
            while (options.length < 4 && options.length < valid.length) {
                const wrong = valid[Math.floor(Math.random() * valid.length)];
                if (!options.includes(wrong.name)) options.push(wrong.name);
            }
            shuffleArray(options);
            quizData.push({
                type: 'district',
                correctAnswer: correct.name,
                options: options,
                districtName: correct.name
            });
            maxPossibleScore += 1;
        }
    } else if (category === 'rivers') {
        const valid = (getRiversData() || []).filter(r => r.name && r.name.trim() !== '');
        if (valid.length < 1) {
            alert('В данном регионе нет рек в базе данных.');
            exitQuizDirectly();
            return;
        }
        for (let i = 0; i < count; i++) {
            const correct = valid[i % valid.length];
            const options = [correct.name];
            while (options.length < 4 && options.length < valid.length) {
                const wrong = valid[Math.floor(Math.random() * valid.length)];
                if (!options.includes(wrong.name)) options.push(wrong.name);
            }
            shuffleArray(options);
            quizData.push({
                type: 'river',
                correctAnswer: correct.name,
                options: options,
                riverName: correct.name
            });
            maxPossibleScore += 1;
        }
        shuffleArray(quizData);
    } else if (category === 'centers') {
        const valid = (getCentersData() || []).filter(c => c.name && c.name.trim() !== '');
        if (valid.length < 1) {
            alert('Недостаточно данных об административных центрах.');
            exitQuizDirectly();
            return;
        }
        for (let i = 0; i < count; i++) {
            const correct = valid[Math.floor(Math.random() * valid.length)];
            quizData.push({
                type: 'center',
                correctAnswer: correct.name,
                correctLat: correct.lat,
                correctLon: correct.lon,
                centerName: correct.name
            });
            maxPossibleScore += 3;
        }
    } else if (category === 'neighbors') {
        const validPool = (getNeighborsData() || []).filter(d => d.name && d.name.trim() !== '' && d.neighbors && d.neighbors.length >= 1);
        const allNames = validPool.map(d => d.name);
        if (validPool.length === 0) {
            alert('Недостаточно данных о топологии.');
            exitQuizDirectly();
            return;
        }
        for (let i = 0; i < count; i++) {
            const current = validPool[Math.floor(Math.random() * validPool.length)];
            const neighbors = [...current.neighbors];
            shuffleArray(neighbors);
            let options = neighbors.slice(0, 3);
            while (options.length < 3) {
                const dummy = allNames[Math.floor(Math.random() * allNames.length)];
                if (!options.includes(dummy) && dummy !== current.name) options.push(dummy);
            }
            const nonNeighbors = allNames.filter(name => name !== current.name && !current.neighbors.includes(name));
            const wrongNeighbor = nonNeighbors.length > 0 ? nonNeighbors[Math.floor(Math.random() * nonNeighbors.length)] : allNames[0];
            options.push(wrongNeighbor);
            shuffleArray(options);
            quizData.push({
                type: 'neighbor',
                districtName: current.name,
                correctAnswer: wrongNeighbor,
                options: options
            });
            maxPossibleScore += 1;
        }
    } else {
        // 'mixed' - сбалансированная комбинация всех доступных типов
        const hasDistricts = getDistrictsData() && getDistrictsData().length >= 2;
        const hasRivers = getRiversData() && getRiversData().length >= 1;
        const hasCenters = getCentersData() && getCentersData().length >= 1;
        const hasNeighbors = getNeighborsData() && getNeighborsData().some(d => d.neighbors && d.neighbors.length >= 1);

        const availableTypes = [];
        if (hasDistricts) availableTypes.push('districts');
        if (hasNeighbors) availableTypes.push('neighbors');
        if (hasRivers) availableTypes.push('rivers');
        if (hasCenters) availableTypes.push('centers');

        if (availableTypes.length === 0) {
            alert('Недостаточно данных для проведения экзамена.');
            exitQuizDirectly();
            return;
        }

        const validDistricts = (getDistrictsData() || []).filter(d => d.name && d.name.trim() !== '');
        const validRivers = (getRiversData() || []).filter(r => r.name && r.name.trim() !== '');
        const validCenters = (getCentersData() || []).filter(c => c.name && c.name.trim() !== '');
        const validNeighborsPool = (getNeighborsData() || []).filter(d => d.name && d.name.trim() !== '' && d.neighbors && d.neighbors.length >= 1);
        const allNeighborNames = validNeighborsPool.map(d => d.name);

        for (let i = 0; i < count; i++) {
            const qType = availableTypes[i % availableTypes.length];
            if (qType === 'districts' && validDistricts.length >= 2) {
                const correct = validDistricts[Math.floor(Math.random() * validDistricts.length)];
                const options = [correct.name];
                while (options.length < 4 && options.length < validDistricts.length) {
                    const wrong = validDistricts[Math.floor(Math.random() * validDistricts.length)];
                    if (!options.includes(wrong.name)) options.push(wrong.name);
                }
                shuffleArray(options);
                quizData.push({
                    type: 'district',
                    correctAnswer: correct.name,
                    options: options,
                    districtName: correct.name
                });
                maxPossibleScore += 1;
            } else if (qType === 'rivers' && validRivers.length >= 1) {
                const correct = validRivers[Math.floor(Math.random() * validRivers.length)];
                const options = [correct.name];
                while (options.length < 4 && options.length < validRivers.length) {
                    const wrong = validRivers[Math.floor(Math.random() * validRivers.length)];
                    if (!options.includes(wrong.name)) options.push(wrong.name);
                }
                shuffleArray(options);
                quizData.push({
                    type: 'river',
                    correctAnswer: correct.name,
                    options: options,
                    riverName: correct.name
                });
                maxPossibleScore += 1;
            } else if (qType === 'centers' && validCenters.length >= 1) {
                const correct = validCenters[Math.floor(Math.random() * validCenters.length)];
                quizData.push({
                    type: 'center',
                    correctAnswer: correct.name,
                    correctLat: correct.lat,
                    correctLon: correct.lon,
                    centerName: correct.name
                });
                maxPossibleScore += 3;
            } else if (qType === 'neighbors' && validNeighborsPool.length >= 1) {
                const current = validNeighborsPool[Math.floor(Math.random() * validNeighborsPool.length)];
                const neighbors = [...current.neighbors];
                shuffleArray(neighbors);
                let options = neighbors.slice(0, 3);
                while (options.length < 3) {
                    const dummy = allNeighborNames[Math.floor(Math.random() * allNeighborNames.length)];
                    if (!options.includes(dummy) && dummy !== current.name) options.push(dummy);
                }
                const nonNeighbors = allNeighborNames.filter(name => name !== current.name && !current.neighbors.includes(name));
                const wrongNeighbor = nonNeighbors.length > 0 ? nonNeighbors[Math.floor(Math.random() * nonNeighbors.length)] : allNeighborNames[0];
                options.push(wrongNeighbor);
                shuffleArray(options);
                quizData.push({
                    type: 'neighbor',
                    districtName: current.name,
                    correctAnswer: wrongNeighbor,
                    options: options
                });
                maxPossibleScore += 1;
            }
        }
        shuffleArray(quizData);
    }

    totalQuestions = quizData.length;
    showQuestion();
}

async function startPuzzleMode() {
    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) exitHeatmapMode();
    currentSessionMistakes = [];
    currentSessionMistakesDetails = [];
    const startButton = document.getElementById('btn-start-puzzle');
    if (startButton) startButton.disabled = true;
    let rawPuzzleData;
    try {
        rawPuzzleData = await ensurePuzzleData();
    } catch (error) {
        const message = `Не удалось загрузить пазл: ${error.message}. Повторите попытку.`;
        if (typeof DuelManager !== 'undefined' && DuelManager.active) DuelManager.showDuelToast('error', message);
        else alert(message);
        return;
    } finally {
        if (startButton) startButton.disabled = false;
    }
    if (!rawPuzzleData || rawPuzzleData.length < 2) {
        if (typeof DuelManager !== 'undefined' && DuelManager.active) {
            DuelManager.showDuelToast('error', 'Для запуска пазла в этом регионе недостаточно данных');
        } else {
            alert('Для запуска режима пазла требуются пространственные данные районов этого региона.');
        }
        return;
    }

    const map = getMapObject();
    if (!map) {
        alert('Карта еще не инициализирована. Подождите пару секунд.');
        return;
    }

    const sidePanel = document.getElementById('quiz-controls');
    if (sidePanel) sidePanel.classList.remove('collapsed');
    document.body.classList.remove('ui-collapsed');

    currentQuiz = 'puzzle';
    isPuzzleMode = true;

    removePuzzleGhost();
    stopTimer();
    stopGlobalExamTimer();
    disableAntiCheat();
    closeInfoCard();
    clearMarkers();
    resetActiveHighlight(false);
    disablePopups();

    document.getElementById('normal-mode').style.display = 'none';
    document.getElementById('study-mode').style.display = 'none';
    document.getElementById('quiz-mode').style.display = 'none';
    document.getElementById('results-mode').style.display = 'none';
    const pm = document.getElementById('puzzle-mode');
    if (pm) pm.style.display = 'block';

    setBasemapVisible(false);

    hideAllMapLayersForPuzzle();

    puzzleDistricts = JSON.parse(JSON.stringify(rawPuzzleData));
    puzzlePlacedDistricts = new Set();
    puzzleSlotLayers = {};
    puzzlePlacedMarkers = [];
    puzzleMistakes = 0;
    puzzleHintsUsed = 0;
    puzzleStartTime = Date.now();

    renderPuzzleRegionOutline();

    const isDuelPuzzle = typeof DuelManager !== 'undefined' && DuelManager.active && DuelManager.roomState;
    const duelRoom = isDuelPuzzle ? DuelManager.roomState : null;
    if (duelRoom && duelRoom.puzzle_anchor_id) {
        puzzleAnchorDistrict = puzzleDistricts.find(d => String(d.id) === String(duelRoom.puzzle_anchor_id)) || puzzleDistricts[0];
    } else {
        const randomIndex = Math.floor(Math.random() * puzzleDistricts.length);
        puzzleAnchorDistrict = puzzleDistricts[randomIndex];
    }

    placeDistrictOnMap(puzzleAnchorDistrict, true, true);

    const remaining = puzzleDistricts.filter(d => d.id !== puzzleAnchorDistrict.id);
    if (duelRoom && Array.isArray(duelRoom.puzzle_piece_ids) && duelRoom.puzzle_piece_ids.length > 0) {
        const byId = new Map(remaining.map(d => [String(d.id), d]));
        puzzleUnplacedQueue = duelRoom.puzzle_piece_ids.map(pid => byId.get(String(pid))).filter(Boolean);
        const queuedSet = new Set(puzzleUnplacedQueue.map(d => String(d.id)));
        remaining.forEach(d => {
            if (!queuedSet.has(String(d.id))) puzzleUnplacedQueue.push(d);
        });
    } else {
        puzzleUnplacedQueue = remaining;
        shuffleArray(puzzleUnplacedQueue);
    }

    if (duelRoom) {
        const myPlayer = (duelRoom.players || []).find(p => p.player_id === DuelManager.playerId);
        if (myPlayer && Array.isArray(myPlayer.placed_ids) && myPlayer.placed_ids.length > 0) {
            const restoredSet = new Set(myPlayer.placed_ids.map(String));
            puzzleDistricts.forEach(d => {
                if (restoredSet.has(String(d.id)) && !puzzlePlacedDistricts.has(d.id)) {
                    placeDistrictOnMap(d, false, true);
                }
            });
            puzzleUnplacedQueue = puzzleUnplacedQueue.filter(d => !puzzlePlacedDistricts.has(d.id));
            puzzleMistakes = myPlayer.mistakes || 0;
        }
    }

    const initialNeighbor = puzzleUnplacedQueue.find(d => isDistrictNeighborOfPlaced(d)) || puzzleUnplacedQueue[0];
    if (initialNeighbor) {
        setActivePuzzlePiece(initialNeighbor);
    }

    renderPuzzleTray();

    updatePuzzleProgress();

    resetMapView();

    startPuzzleTimer();

    setupPuzzleDropZone();

    showPuzzleFloatingMessage(`⭐ Опорный район: «${escapeHtml(puzzleAnchorDistrict.name)}» зафиксирован! Присоединяйте соседние районы к нему.`, '#0284C7');
}

function hideAllMapLayersForPuzzle() {
    const map = getMapObject();
    if (!map) return;
    puzzleSavedLayerStyles = [];

    map.eachLayer(function(layer) {
        if (layer.options && layer.options.isPuzzleLayer) return;

        if (layer.feature && layer.setStyle) {
            puzzleSavedLayerStyles.push({
                layer: layer,
                opacity: layer.options.opacity !== undefined ? layer.options.opacity : 1,
                fillOpacity: layer.options.fillOpacity !== undefined ? layer.options.fillOpacity : 0.6
            });
            try {
                layer.setStyle({ opacity: 0, fillOpacity: 0 });
            } catch(e) {}
        } else if (layer instanceof L.Marker || layer instanceof L.CircleMarker) {
            if (layer.setOpacity) {
                const el = typeof layer.getElement === 'function' ? layer.getElement() : null;
                puzzleSavedLayerStyles.push({
                    layer: layer,
                    isMarker: true,
                    opacity: 1,
                    prevPointerEvents: el ? el.style.pointerEvents : ''
                });
                try { layer.setOpacity(0); } catch(e) {}
                if (el) el.style.pointerEvents = 'none';
            }
        }
    });
}

function restoreMapLayersAfterPuzzle() {
    puzzleSavedLayerStyles.forEach(item => {
        try {
            if (item.isMarker && item.layer.setOpacity) {
                item.layer.setOpacity(item.opacity);
                const el = typeof item.layer.getElement === 'function' ? item.layer.getElement() : null;
                if (el) el.style.pointerEvents = item.prevPointerEvents || '';
            } else if (item.layer.setStyle) {
                item.layer.setStyle({
                    opacity: item.opacity,
                    fillOpacity: item.fillOpacity
                });
            }
        } catch(e) {}
    });
    puzzleSavedLayerStyles = [];
}

function renderPuzzleRegionOutline() {
    const map = getMapObject();
    if (!map) return;

    if (puzzleOutlineLayer) {
        try { map.removeLayer(puzzleOutlineLayer); } catch(e) {}
        puzzleOutlineLayer = null;
    }

    const outlineData = getRegionOutlineData();
    if (outlineData) {
        try {
            puzzleOutlineLayer = L.geoJSON(outlineData, {
                style: {
                    color: '#334155',
                    weight: 3.0,
                    opacity: 0.9,
                    fillColor: '#F8FAFC',
                    fillOpacity: 0.85,
                    dashArray: null
                },
                interactive: false
            });
            puzzleOutlineLayer.options = puzzleOutlineLayer.options || {};
            puzzleOutlineLayer.options.isPuzzleLayer = true;
            puzzleOutlineLayer.addTo(map);
        } catch(e) {
            console.warn('Не удалось отобразить внешний контур региона:', e);
        }
    }
}

function renderPuzzleSlots() {
    const map = getMapObject();
    if (!map) return;

    for (let id in puzzleSlotLayers) {
        try { map.removeLayer(puzzleSlotLayers[id]); } catch(e) {}
    }
    puzzleSlotLayers = {};
}

function placeDistrictOnMap(district, isAnchor = false, silentSync = false) {
    const map = getMapObject();
    if (!map || !district || !district.geojson) return;

    puzzlePlacedDistricts.add(district.id);
    const placedCount = puzzlePlacedDistricts.size;
    const userPlacedCount = Math.max(0, placedCount - (puzzleAnchorDistrict ? 1 : 0));

    if (typeof DuelManager !== 'undefined' && DuelManager.active && !isAnchor && !silentSync) {
        DuelManager.submitPuzzlePiece(userPlacedCount, puzzleMistakes, district.name, district.id);
    }
    const pieceColor = isAnchor ? '#2563EB' : getPuzzlePieceColor(placedCount);

    try {
        const layer = L.geoJSON(district.geojson, {
            style: {
                color: isAnchor ? '#1E40AF' : '#0F766E',
                weight: isAnchor ? 3.0 : 2.2,
                opacity: 1,
                fillColor: pieceColor,
                fillOpacity: 0.88,
                dashArray: null
            },
            interactive: false
        });
        layer.options = layer.options || {};
        layer.options.isPuzzleLayer = true;
        layer.options.districtId = district.id;
        layer.addTo(map);
        puzzleSlotLayers[district.id] = layer;

        if (!isAnchor) {
            // Зеленый импульс примагничивания
            layer.setStyle({
                color: '#10B981',
                weight: 4,
                fillColor: '#6EE7B7',
                fillOpacity: 0.95
            });
            setTimeout(() => {
                if (puzzleSlotLayers[district.id]) {
                    puzzleSlotLayers[district.id].setStyle({
                        color: '#0F766E',
                        weight: 2.2,
                        opacity: 1,
                        fillColor: pieceColor,
                        fillOpacity: 0.88
                    });
                }
            }, 400);
        }
    } catch(err) {
        console.warn('Ошибка фиксации района на карте:', err);
    }

    if (district.centroid && map) {
        const badgeText = isAnchor ? `⭐ ${district.name} (Старт)` : district.name;
        const labelMarker = L.marker([district.centroid[0], district.centroid[1]], {
            icon: L.divIcon({
                className: 'puzzle-placed-label',
                html: `<div style="font-size: 10px; font-weight: 800; color: ${isAnchor ? '#1E3A8A' : '#0F172A'}; text-shadow: 0 1px 2px white, 0 0 4px white, 0 0 6px white; white-space: nowrap; pointer-events: none;">${badgeText}</div>`,
                iconSize: [95, 20],
                iconAnchor: [47, 10]
            }),
            interactive: false
        });
        labelMarker.options = labelMarker.options || {};
        labelMarker.options.isPuzzleLayer = true;
        labelMarker.addTo(map);
        puzzlePlacedMarkers.push(labelMarker);
    }
}

function isDistrictNeighborOfPlaced(district) {
    if (!district) return false;
    if (!puzzlePlacedDistricts || puzzlePlacedDistricts.size === 0) return true;

    if (district.neighbor_ids && Array.isArray(district.neighbor_ids)) {
        for (let nId of district.neighbor_ids) {
            if (puzzlePlacedDistricts.has(nId)) return true;
        }
    }

    const placedNames = new Set();
    for (let pId of puzzlePlacedDistricts) {
        const p = puzzleDistricts.find(d => d.id === pId);
        if (p && p.name) placedNames.add(p.name.trim().toLowerCase());
    }

    if (district.neighbors && Array.isArray(district.neighbors)) {
        for (let nName of district.neighbors) {
            if (nName && (placedNames.has(nName.trim().toLowerCase()) || puzzlePlacedDistricts.has(nName))) {
                return true;
            }
        }
    }

    // Поиск пересечений bounding box с допуском 0.015°
    if (district.bounds) {
        for (let pId of puzzlePlacedDistricts) {
            const placedD = puzzleDistricts.find(d => d.id === pId);
            if (placedD && placedD.bounds) {
                const b1 = district.bounds;
                const b2 = placedD.bounds;
                const tol = 0.015;
                const latOverlap = (b1[0][0] - tol <= b2[1][0]) && (b1[1][0] + tol >= b2[0][0]);
                const lonOverlap = (b1[0][1] - tol <= b2[1][1]) && (b1[1][1] + tol >= b2[0][1]);
                if (latOverlap && lonOverlap) {
                    return true;
                }
            }
        }
    }

    return false;
}

function isPointInGeoJsonPolygon(lat, lng, geojson) {
    if (!geojson || !geojson.type || !geojson.coordinates) return false;

    function pointInRing(pt, ring) {
        let inside = false;
        const x = pt[0], y = pt[1];
        for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
            const xi = ring[i][0], yi = ring[i][1];
            const xj = ring[j][0], yj = ring[j][1];
            const intersect = ((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi);
            if (intersect) inside = !inside;
        }
        return inside;
    }

    const pt = [lng, lat]; // В GeoJSON координаты [lon, lat]

    if (geojson.type === 'Polygon') {
        const rings = geojson.coordinates;
        if (!rings || rings.length === 0) return false;
        if (!pointInRing(pt, rings[0])) return false;
        for (let h = 1; h < rings.length; h++) {
            if (pointInRing(pt, rings[h])) return false;
        }
        return true;
    } else if (geojson.type === 'MultiPolygon') {
        const polys = geojson.coordinates;
        for (let p = 0; p < polys.length; p++) {
            const rings = polys[p];
            if (rings && rings.length > 0) {
                if (pointInRing(pt, rings[0])) {
                    let inHole = false;
                    for (let h = 1; h < rings.length; h++) {
                        if (pointInRing(pt, rings[h])) {
                            inHole = true;
                            break;
                        }
                    }
                    if (!inHole) return true;
                }
            }
        }
        return false;
    }
    return false;
}

function isPointNearDistrict(lat, lng, district, toleranceKm = 14) {
    if (!district) return false;
    if (district.centroid) {
        const dLat = (lat - district.centroid[0]) * 111.0;
        const dLng = (lng - district.centroid[1]) * 111.0 * Math.cos(district.centroid[0] * Math.PI / 180);
        const distKm = Math.sqrt(dLat * dLat + dLng * dLng);
        if (distKm <= toleranceKm) return true;
    }
    if (district.bounds) {
        const b = district.bounds;
        const latBuf = 0.04;
        const lngBuf = 0.05;
        if (lat >= b[0][0] - latBuf && lat <= b[1][0] + latBuf &&
            lng >= b[0][1] - lngBuf && lng <= b[1][1] + lngBuf) {
            return true;
        }
    }
    return false;
}

function setupPuzzleDropZone() {
    const map = getMapObject();
    if (!map) return;
    const markerPane = typeof map.getPane === 'function' ? map.getPane('markerPane') : null;
    if (markerPane) markerPane.style.pointerEvents = 'none';
    const container = map.getContainer();
    if (!container || container._puzzleDropBound) return;
    container._puzzleDropBound = true;

    container.addEventListener('dragenter', handleMapDragEnter);
    container.addEventListener('dragover', handleMapDragOver);
    container.addEventListener('dragleave', handleMapDragLeave);
    container.addEventListener('drop', handleMapDrop);

    try { map.on('click', handleMapPuzzleClick); } catch(e) {}
}

function removePuzzleDropZone() {
    const map = getMapObject();
    if (!map) return;
    const markerPane = typeof map.getPane === 'function' ? map.getPane('markerPane') : null;
    if (markerPane) markerPane.style.pointerEvents = '';
    const container = map.getContainer();
    if (container && container._puzzleDropBound) {
        container._puzzleDropBound = false;
        container.removeEventListener('dragenter', handleMapDragEnter);
        container.removeEventListener('dragover', handleMapDragOver);
        container.removeEventListener('dragleave', handleMapDragLeave);
        container.removeEventListener('drop', handleMapDrop);
        container.classList.remove('puzzle-drop-active');
    }
    try { map.off('click', handleMapPuzzleClick); } catch(e) {}
}

function handleMapPuzzleClick(e) {
    if (!isPuzzleMode || !puzzleActivePiece || !e || !e.latlng) return;
    processPuzzleDropPlacement(puzzleActivePiece, e.latlng);
}

function handleMapDragEnter(e) {
    if (!isPuzzleMode) return;
    e.preventDefault();
    const map = getMapObject();
    if (map) {
        try { map.getContainer().classList.add('puzzle-drop-active'); } catch(err) {}
    }
}

function handleMapDragOver(e) {
    if (!isPuzzleMode) return;
    e.preventDefault();
    if (e.dataTransfer) {
        e.dataTransfer.dropEffect = 'copy';
    }
}

function handleMapDragLeave(e) {
    if (!isPuzzleMode) return;
    const map = getMapObject();
    if (map) {
        try {
            const container = map.getContainer();
            if (!container.contains(e.relatedTarget)) {
                container.classList.remove('puzzle-drop-active');
            }
        } catch(err) {}
    }
}

function handleMapDrop(e) {
    if (!isPuzzleMode) return;
    e.preventDefault();
    window._isHtml5Dragging = false;
    removePuzzleGhost();

    const map = getMapObject();
    if (!map) return;
    try { map.getContainer().classList.remove('puzzle-drop-active'); } catch(err) {}

    let districtId = e.dataTransfer ? e.dataTransfer.getData('text/plain') : null;
    if (!districtId && window._draggedPuzzleDistrictId) {
        districtId = window._draggedPuzzleDistrictId;
    }
    window._draggedPuzzleDistrictId = null;

    if (!districtId) return;

    const targetDistrict = puzzleDistricts.find(p => p.id === districtId);
    if (!targetDistrict) return;

    const container = map.getContainer();
    const rect = container.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const latlng = map.containerPointToLatLng(L.point(x, y));

    processPuzzleDropPlacement(targetDistrict, latlng);
}

function getDistrictTypeHint(name) {
    if (!name) return 'район';
    const n = name.toLowerCase();
    if (n.includes('город') || n.includes('г.о.') || n.startsWith('г.') || n.includes('округ')) {
        return 'городской округ';
    }
    return 'район';
}

function getGeoJsonBounds(geojson) {
    let minLon = Infinity, maxLon = -Infinity;
    let minLat = Infinity, maxLat = -Infinity;

    function processRing(ring) {
        if (!ring || !ring.length) return;
        for (let i = 0; i < ring.length; i++) {
            const lon = ring[i][0];
            const lat = ring[i][1];
            if (lon < minLon) minLon = lon;
            if (lon > maxLon) maxLon = lon;
            if (lat < minLat) minLat = lat;
            if (lat > maxLat) maxLat = lat;
        }
    }

    if (!geojson) return null;
    let geom = geojson;
    if (geom.type === 'Feature' && geom.geometry) {
        geom = geom.geometry;
    }

    if (geom.type === 'Polygon') {
        geom.coordinates.forEach(processRing);
    } else if (geom.type === 'MultiPolygon') {
        geom.coordinates.forEach(poly => poly.forEach(processRing));
    }

    if (minLon === Infinity) return null;
    return { minLon, maxLon, minLat, maxLat };
}

function geoJsonToSvgPath(geojson, width, height, padding = 6) {
    const bounds = getGeoJsonBounds(geojson);
    if (!bounds) return '';
    const { minLon, maxLon, minLat, maxLat } = bounds;

    const midLat = (minLat + maxLat) / 2;
    const cosLat = Math.cos((midLat * Math.PI) / 180);
    const spanLon = Math.max((maxLon - minLon) * cosLat, 0.0001);
    const spanLat = Math.max(maxLat - minLat, 0.0001);

    const wDraw = Math.max(width - 2 * padding, 10);
    const hDraw = Math.max(height - 2 * padding, 10);
    const scale = Math.min(wDraw / spanLon, hDraw / spanLat);

    const contentW = spanLon * scale;
    const contentH = spanLat * scale;
    const offX = padding + (wDraw - contentW) / 2;
    const offY = padding + (hDraw - contentH) / 2;

    function ringToPath(ring) {
        if (!ring || ring.length < 3) return '';
        let d = '';
        for (let i = 0; i < ring.length; i++) {
            const lon = ring[i][0];
            const lat = ring[i][1];
            const x = (offX + (lon - minLon) * cosLat * scale).toFixed(1);
            const y = (offY + (maxLat - lat) * scale).toFixed(1);
            d += (i === 0 ? 'M' : 'L') + x + ' ' + y + ' ';
        }
        return d + 'Z ';
    }

    let geom = geojson;
    if (geom.type === 'Feature' && geom.geometry) geom = geom.geometry;

    let pathStr = '';
    if (geom.type === 'Polygon') {
        geom.coordinates.forEach(ring => { pathStr += ringToPath(ring); });
    } else if (geom.type === 'MultiPolygon') {
        geom.coordinates.forEach(p => {
            p.forEach(ring => { pathStr += ringToPath(ring); });
        });
    }
    return pathStr.trim();
}

function generateDistrictSvg(piece, width = 86, height = 56, options = {}) {
    if (!piece || !piece.geojson) {
        return `<svg viewBox="0 0 ${width} ${height}" class="puzzle-svg-shape"><rect width="${width}" height="${height}" rx="6" fill="#F1F5F9"/></svg>`;
    }
    const padding = options.padding !== undefined ? options.padding : 5;
    const pathD = geoJsonToSvgPath(piece.geojson, width, height, padding);
    const strokeColor = options.strokeColor || '#334155';
    const fillColor = options.fillColor || '#E2E8F0';
    const strokeWidth = options.strokeWidth || 1.6;
    const uniqueGradId = `pgrad-${piece.id}-${width}-${Math.floor(Math.random() * 100000)}`;

    return `
        <svg viewBox="0 0 ${width} ${height}" class="puzzle-svg-shape" preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg">
            <defs>
                <linearGradient id="${uniqueGradId}" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stop-color="${fillColor}" stop-opacity="0.95"/>
                    <stop offset="100%" stop-color="${fillColor}" stop-opacity="0.80"/>
                </linearGradient>
            </defs>
            <path d="${pathD}" 
                  fill="url(#${uniqueGradId})" 
                  stroke="${strokeColor}" 
                  stroke-width="${strokeWidth}" 
                  stroke-linejoin="round" 
                  stroke-linecap="round" 
                  fill-rule="evenodd" />
        </svg>
    `;
}

function generateDragSilhouette(piece, map) {
    if (!piece || !piece.geojson || !map) return null;

    try {
        const zoom = map.getZoom();
        let geom = piece.geojson;
        if (geom.type === 'Feature' && geom.geometry) geom = geom.geometry;

        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;

        function projectRing(ring) {
            if (!ring || !ring.length) return [];
            return ring.map(([lon, lat]) => {
                const pt = map.project(L.latLng(lat, lon), zoom);
                if (pt.x < minX) minX = pt.x;
                if (pt.x > maxX) maxX = pt.x;
                if (pt.y < minY) minY = pt.y;
                if (pt.y > maxY) maxY = pt.y;
                return pt;
            });
        }

        let projectedPolys = [];
        if (geom.type === 'Polygon') {
            projectedPolys.push(geom.coordinates.map(projectRing));
        } else if (geom.type === 'MultiPolygon') {
            projectedPolys = geom.coordinates.map(poly => poly.map(projectRing));
        }

        if (minX === Infinity || maxX <= minX || maxY <= minY) return null;

        const pad = 4;
        const width = Math.max(Math.round(maxX - minX), 14);
        const height = Math.max(Math.round(maxY - minY), 14);
        const totalW = width + pad * 2;
        const totalH = height + pad * 2;

        let pathD = '';
        projectedPolys.forEach(poly => {
            poly.forEach(ring => {
                if (ring.length < 3) return;
                for (let i = 0; i < ring.length; i++) {
                    const x = (ring[i].x - minX + pad).toFixed(1);
                    const y = (ring[i].y - minY + pad).toFixed(1);
                    pathD += (i === 0 ? 'M' : 'L') + x + ' ' + y + ' ';
                }
                pathD += 'Z ';
            });
        });

        let offsetX = Math.round(totalW / 2);
        let offsetY = Math.round(totalH / 2);

        if (piece.centroid) {
            try {
                const cPt = map.project(L.latLng(piece.centroid[0], piece.centroid[1]), zoom);
                offsetX = Math.round(Math.max(0, Math.min(totalW, cPt.x - minX + pad)));
                offsetY = Math.round(Math.max(0, Math.min(totalH, cPt.y - minY + pad)));
            } catch(e) {}
        }

        const svgMarkup = `
            <svg width="${totalW}" height="${totalH}" viewBox="0 0 ${totalW} ${totalH}" xmlns="http://www.w3.org/2000/svg" style="display: block; overflow: visible;">
                <path d="${pathD.trim()}" 
                      fill="rgba(37, 99, 235, 0.52)" 
                      stroke="#1D4ED8" 
                      stroke-width="2.5" 
                      stroke-linejoin="round" 
                      stroke-linecap="round" 
                      fill-rule="evenodd" />
            </svg>
        `;

        return { svgMarkup, totalW, totalH, offsetX, offsetY };
    } catch(err) {
        console.warn('Error computing true-scale drag silhouette:', err);
        return null;
    }
}

function createPuzzleGhost(piece, clientX, clientY) {
    if (!piece) return;

    removePuzzleGhost();

    const map = getMapObject();
    const trueScale = generateDragSilhouette(piece, map);

    let totalW, totalH, offsetX, offsetY, svgMarkup;
    if (trueScale) {
        totalW = trueScale.totalW;
        totalH = trueScale.totalH;
        offsetX = trueScale.offsetX;
        offsetY = trueScale.offsetY;
        svgMarkup = trueScale.svgMarkup;
    } else {
        totalW = 120;
        totalH = 80;
        offsetX = 60;
        offsetY = 40;
        svgMarkup = generateDistrictSvg(piece, totalW, totalH, {
            fillColor: 'rgba(37, 99, 235, 0.52)',
            strokeColor: '#1D4ED8',
            strokeWidth: 2.5,
            padding: 6
        });
    }

    window._puzzleGhostOffsetX = offsetX;
    window._puzzleGhostOffsetY = offsetY;

    const ghost = document.createElement('div');
    ghost.id = 'puzzle-drag-ghost';
    ghost.className = 'puzzle-drag-ghost-active';
    ghost.style.position = 'fixed';
    ghost.style.left = '0px';
    ghost.style.top = '0px';
    ghost.style.width = totalW + 'px';
    ghost.style.height = totalH + 'px';
    ghost.style.pointerEvents = 'none';
    ghost.style.zIndex = '999999';
    ghost.style.willChange = 'transform';
    ghost.style.opacity = '0.92';
    ghost.style.filter = 'drop-shadow(0 8px 24px rgba(37, 99, 235, 0.45))';
    ghost.style.userSelect = 'none';
    ghost.style.cursor = 'grabbing';
    ghost.style.transform = `translate3d(${clientX - offsetX}px, ${clientY - offsetY}px, 0)`;
    ghost.innerHTML = svgMarkup;

    document.body.appendChild(ghost);
}

function updatePuzzleGhostPosition(clientX, clientY) {
    const ghost = document.getElementById('puzzle-drag-ghost');
    if (!ghost) return;
    const offsetX = window._puzzleGhostOffsetX || 0;
    const offsetY = window._puzzleGhostOffsetY || 0;
    ghost.style.transform = `translate3d(${clientX - offsetX}px, ${clientY - offsetY}px, 0)`;
}

function removePuzzleGhost() {
    const ghost = document.getElementById('puzzle-drag-ghost');
    if (ghost && ghost.parentNode) {
        ghost.parentNode.removeChild(ghost);
    }
    window.removeEventListener('dragover', handleGlobalDragOver);
    window.removeEventListener('dragend', handlePuzzleDragEnd);
}

let isPointerDragging = false;
let pointerDragPiece = null;
let pointerDragStartPt = null;

function handlePuzzleDragStart(e, districtId) {
    if (!isPuzzleMode) return;
    window._isHtml5Dragging = true;
    window._draggedPuzzleDistrictId = districtId;

    const piece = puzzleDistricts.find(p => p.id === districtId);
    if (!piece) return;

    setActivePuzzlePiece(piece);

    const targetEl = e.currentTarget || e.target;
    if (targetEl && targetEl.classList) {
        targetEl.classList.add('dragging');
    }

    if (e.dataTransfer) {
        e.dataTransfer.setData('text/plain', districtId);
        e.dataTransfer.effectAllowed = 'copyMove';

            const emptyImg = new Image();
        emptyImg.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
        try {
            e.dataTransfer.setDragImage(emptyImg, 0, 0);
        } catch(err) {}
    }

    const startX = (e.clientX && e.clientX > 0) ? e.clientX : (window.innerWidth / 2);
    const startY = (e.clientY && e.clientY > 0) ? e.clientY : (window.innerHeight / 2);
    createPuzzleGhost(piece, startX, startY);

    window.addEventListener('dragover', handleGlobalDragOver, { passive: false });
    window.addEventListener('dragend', handlePuzzleDragEnd);
}

function handleGlobalDragOver(e) {
    if (!isPuzzleMode) return;
    e.preventDefault();
    if (e.dataTransfer) {
        e.dataTransfer.dropEffect = 'copy';
    }

    if (e.clientX || e.clientY) {
        updatePuzzleGhostPosition(e.clientX, e.clientY);
    }

    const map = getMapObject();
    if (map) {
        try {
            const container = map.getContainer();
            const rect = container.getBoundingClientRect();
            if (e.clientX >= rect.left && e.clientX <= rect.right &&
                e.clientY >= rect.top && e.clientY <= rect.bottom) {
                container.classList.add('puzzle-drop-active');
            } else {
                container.classList.remove('puzzle-drop-active');
            }
        } catch(err) {}
    }
}

function handlePuzzleDragEnd(e) {
    window._isHtml5Dragging = false;
    window._draggedPuzzleDistrictId = null;
    removePuzzleGhost();

    document.querySelectorAll('.puzzle-silhouette-card.dragging, .puzzle-chip.dragging, .puzzle-target-card.dragging').forEach(el => {
        el.classList.remove('dragging');
    });

    const map = getMapObject();
    if (map) {
        try {
            map.getContainer().classList.remove('puzzle-drop-active');
        } catch(err) {}
    }
}

function handlePuzzlePointerDown(e, districtId) {
    if (!isPuzzleMode) return;
    if (e.button !== undefined && e.button !== 0) return; // Только основная кнопка мыши или палец

    const piece = puzzleDistricts.find(p => p.id === districtId);
    if (!piece) return;

    pointerDragPiece = piece;
    pointerDragStartPt = { x: e.clientX, y: e.clientY };
    isPointerDragging = false;

    window.addEventListener('pointermove', onWindowPointerMove, { passive: false });
    window.addEventListener('pointerup', onWindowPointerUp);
    window.addEventListener('pointercancel', onWindowPointerUp);
}

function onWindowPointerMove(e) {
    if (e.pointerType === 'touch' && e.cancelable) {
        e.preventDefault();
    }
    if (!pointerDragPiece || !pointerDragStartPt) return;

        if (window._isHtml5Dragging) return;

    const dx = e.clientX - pointerDragStartPt.x;
    const dy = e.clientY - pointerDragStartPt.y;

    if (!isPointerDragging) {
        if (Math.hypot(dx, dy) > 5) {
            isPointerDragging = true;
            window._draggedPuzzleDistrictId = pointerDragPiece.id;
            setActivePuzzlePiece(pointerDragPiece);
            createPuzzleGhost(pointerDragPiece, e.clientX, e.clientY);
        }
    }

    if (isPointerDragging) {
        if (e.cancelable) e.preventDefault();
        updatePuzzleGhostPosition(e.clientX, e.clientY);

        const map = getMapObject();
        if (map) {
            try {
                const container = map.getContainer();
                const rect = container.getBoundingClientRect();
                if (e.clientX >= rect.left && e.clientX <= rect.right &&
                    e.clientY >= rect.top && e.clientY <= rect.bottom) {
                    container.classList.add('puzzle-drop-active');
                } else {
                    container.classList.remove('puzzle-drop-active');
                }
            } catch(err) {}
        }
    }
}

function onWindowPointerUp(e) {
    window.removeEventListener('pointermove', onWindowPointerMove);
    window.removeEventListener('pointerup', onWindowPointerUp);
    window.removeEventListener('pointercancel', onWindowPointerUp);

    if (window._isHtml5Dragging) {
        pointerDragPiece = null;
        pointerDragStartPt = null;
        isPointerDragging = false;
        return;
    }

    if (isPointerDragging && pointerDragPiece) {
        const piece = pointerDragPiece;
        removePuzzleGhost();

        const map = getMapObject();
        if (map) {
            try {
                const container = map.getContainer();
                container.classList.remove('puzzle-drop-active');
                const rect = container.getBoundingClientRect();
                if (e.clientX >= rect.left && e.clientX <= rect.right &&
                    e.clientY >= rect.top && e.clientY <= rect.bottom) {
                    const x = e.clientX - rect.left;
                    const y = e.clientY - rect.top;
                    const latlng = map.containerPointToLatLng(L.point(x, y));
                    processPuzzleDropPlacement(piece, latlng);
                }
            } catch(err) {}
        }
    }

    pointerDragPiece = null;
    pointerDragStartPt = null;
    isPointerDragging = false;
}

function processPuzzleDropPlacement(targetDistrict, latlng) {
    if (!targetDistrict || !latlng) return;

    if (puzzlePlacedDistricts.has(targetDistrict.id)) {
        showPuzzleFloatingMessage(`ℹ️ Район «${escapeHtml(targetDistrict.name)}» уже установлен на карте!`, '#0284C7');
        return;
    }

        const directHit = isPointInGeoJsonPolygon(latlng.lat, latlng.lng, targetDistrict.geojson);
    const nearTarget = isPointNearDistrict(latlng.lat, latlng.lng, targetDistrict, 14);

    let landedInsideOther = null;
    for (let d of puzzleDistricts) {
        if (d.id !== targetDistrict.id && isPointInGeoJsonPolygon(latlng.lat, latlng.lng, d.geojson)) {
            landedInsideOther = d;
            break;
        }
    }

    if (!directHit && (!nearTarget || landedInsideOther)) {
        if (landedInsideOther) {
            triggerPuzzleMismatch(targetDistrict, `❌ Вы сбросили «${escapeHtml(targetDistrict.name)}» на место района «${escapeHtml(landedInsideOther.name)}». Найдите его собственное расположение!`);
        } else {
            triggerPuzzleMismatch(targetDistrict, `❌ Геометрический промах! Район «${escapeHtml(targetDistrict.name)}» находится в другом месте.`);
        }
        return;
    }

        const isNeighbor = isDistrictNeighborOfPlaced(targetDistrict);
    if (!isNeighbor) {
        triggerPuzzleMismatch(targetDistrict, `⚠️ Топологический запрет! Район «${escapeHtml(targetDistrict.name)}» не граничит ни с одним из уже собранных районов ядра. Сначала присоедините его соседей!`);
        return;
    }

        placePuzzleDistrict(targetDistrict);
}

function placePuzzleDistrict(district) {
        placeDistrictOnMap(district, false);

    showPuzzleFloatingMessage(`🧲 Отлично! «${escapeHtml(district.name)}» пристыкован к ядру региона!`, '#10B981');

    puzzleUnplacedQueue = puzzleUnplacedQueue.filter(p => p.id !== district.id);
    updatePuzzleProgress();

    if (puzzleUnplacedQueue.length === 0) {
        if (typeof DuelManager !== 'undefined' && (DuelManager.active || DuelManager.hasFinished)) {
            showPuzzleFloatingMessage('🎉 Все районы собраны! Фиксируем итоги дуэли...', '#10B981');
        } else {
            setTimeout(finishPuzzleVictory, 600);
        }
        return;
    }

        const nextAvailableNeighbor = puzzleUnplacedQueue.find(d => isDistrictNeighborOfPlaced(d)) || puzzleUnplacedQueue[0];
    if (nextAvailableNeighbor) {
        setActivePuzzlePiece(nextAvailableNeighbor);
    }

    renderPuzzleTray();
}

function triggerPuzzleMismatch(targetDistrict, message = null) {
    puzzleMistakes++;
    if (targetDistrict && targetDistrict.name) {
        currentSessionMistakes.push(targetDistrict.name);
        if (Array.isArray(currentSessionMistakesDetails)) {
            currentSessionMistakesDetails.push({
                type: 'puzzle',
                targetName: targetDistrict.name,
                correctAnswer: targetDistrict.name,
                studentAnswer: 'Неверный слот',
                explanation: `Район «${escapeHtml(targetDistrict.name)}» был помещен не в свой контур.`,
                questionIndex: currentSessionMistakesDetails.length + 1
            });
        }
    }

    const card = document.getElementById('puzzle-active-piece-card');
    if (card) {
        card.classList.remove('shake');
        void card.offsetWidth;
        card.classList.add('shake');
        setTimeout(() => card.classList.remove('shake'), 450);
    }

    const trayCard = document.querySelector(`.puzzle-silhouette-card[data-id="${targetDistrict.id}"], .puzzle-chip[data-id="${targetDistrict.id}"]`);
    if (trayCard) {
        trayCard.classList.remove('shake');
        void trayCard.offsetWidth;
        trayCard.classList.add('shake');
        setTimeout(() => trayCard.classList.remove('shake'), 450);
    }

    const defaultMsg = `❌ Неверно! Район «${escapeHtml(targetDistrict.name)}» не пристыкован.`;
    showPuzzleFloatingMessage(message || defaultMsg, '#DC2626');
    updatePuzzleProgress();
    if (typeof DuelManager !== 'undefined' && DuelManager.active) {
        DuelManager.submitPuzzleMistake(puzzleMistakes, targetDistrict ? targetDistrict.name : '');
    }
}

function handlePuzzleSlotClick(clickedId, slotLayer) {
    if (!isPuzzleMode || !puzzleActivePiece) return;
    const target = puzzleDistricts.find(p => p.id === clickedId) || puzzleActivePiece;
    if (target.centroid) {
        processPuzzleDropPlacement(puzzleActivePiece, { lat: target.centroid[0], lng: target.centroid[1] });
    }
}

function setActivePuzzlePiece(piece) {
    puzzleActivePiece = piece;
    if (!piece) return;

    const nameEl = document.getElementById('puzzle-active-name');
    const infoEl = document.getElementById('puzzle-active-info');
    const card = document.getElementById('puzzle-active-piece-card');
    const badgeEl = document.getElementById('puzzle-active-badge');
    let previewEl = document.getElementById('puzzle-active-preview');

    const isNeighbor = isDistrictNeighborOfPlaced(piece);

    if (nameEl) nameEl.textContent = piece.name;
    if (badgeEl) {
        badgeEl.textContent = isNeighbor ? '🔗 Сосед ядра (доступен)' : getDistrictTypeHint(piece.name);
        badgeEl.className = isNeighbor ? 'puzzle-type-badge neighbor-ready' : 'puzzle-type-badge';
    }

    if (infoEl) {
        let centerStr = piece.center ? `Центр: ${piece.center}` : '';
        let areaStr = piece.area ? `Площадь: ~${Number(piece.area).toLocaleString('ru-RU')} км²` : '';
        let statusStr = isNeighbor ? '🟢 Граничит с ядром' : '🔒 Не примыкает к ядру';
        let parts = [centerStr, areaStr, statusStr].filter(Boolean);
        infoEl.textContent = parts.length > 0 ? parts.join(' | ') : 'Перетащите силуэт на карту';
    }

    if (!previewEl && card && nameEl) {
        previewEl = document.createElement('div');
        previewEl.id = 'puzzle-active-preview';
        previewEl.className = 'puzzle-active-preview-wrap';
        card.insertBefore(previewEl, nameEl);
    }

    if (previewEl) {
        previewEl.innerHTML = generateDistrictSvg(piece, 140, 84, {
            fillColor: isNeighbor ? '#DCFCE7' : '#FEF3C7',
            strokeColor: isNeighbor ? '#16A34A' : '#D97706',
            strokeWidth: 2.2,
            padding: 6
        });
    }

    if (card) {
        card.setAttribute('draggable', 'true');
        card.ondragstart = (e) => handlePuzzleDragStart(e, piece.id);
        card.ondragend = (e) => handlePuzzleDragEnd(e);
        card.onpointerdown = (e) => handlePuzzlePointerDown(e, piece.id);
        card.title = `Перетащите силуэт «${piece.name}» на карту`;
    }

    document.querySelectorAll('.puzzle-silhouette-card, .puzzle-chip').forEach(chip => {
        if (chip.getAttribute('data-id') === piece.id) {
            chip.classList.add('active');
            chip.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else {
            chip.classList.remove('active');
        }
    });
}

function renderPuzzleTray() {
    const tray = document.getElementById('puzzle-tray-container');
    if (!tray) return;

    if (!puzzleUnplacedQueue || puzzleUnplacedQueue.length === 0) {
        tray.innerHTML = `
            <div style="grid-column: 1 / -1; padding: 24px 12px; text-align: center; color: #166534; font-weight: 700; font-size: 13px;">
                🎉 Все районы успешно присоединены к региону!
            </div>
        `;
        return;
    }

    let html = '';
    puzzleUnplacedQueue.forEach(p => {
        const isActive = puzzleActivePiece && puzzleActivePiece.id === p.id;
        const isNeighbor = isDistrictNeighborOfPlaced(p);
        const typeHint = getDistrictTypeHint(p.name);
        const badgeText = isNeighbor ? '🔗 Сосед ядра' : typeHint;
        const badgeClass = isNeighbor ? 'puzzle-card-badge neighbor-ready' : 'puzzle-card-badge';
        const cardConnectableClass = isNeighbor ? 'neighbor-connectable' : '';

        const svgMarkup = generateDistrictSvg(p, 86, 54, {
            fillColor: isActive ? '#DBEAFE' : (isNeighbor ? '#F0FDF4' : '#F8FAFC'),
            strokeColor: isActive ? '#2563EB' : (isNeighbor ? '#16A34A' : '#64748B'),
            strokeWidth: isActive ? 2.0 : 1.6,
            padding: 5
        });

        html += `
            <div class="puzzle-silhouette-card puzzle-chip ${cardConnectableClass} ${isActive ? 'active' : ''}" 
                 data-id="${p.id}" 
                 draggable="true" 
                 ondragstart="handlePuzzleDragStart(event, '${p.id}')" 
                 ondragend="handlePuzzleDragEnd(event)" 
                 onpointerdown="handlePuzzlePointerDown(event, '${p.id}')" 
                 onclick="selectPuzzlePieceById('${p.id}')" 
                 title="«${escapeHtml(p.name)}» ${isNeighbor ? '— граничит с ядром, готов к стыковке!' : '— ждет соседних районов'}">
                <span class="${badgeClass}">${badgeText}</span>
                <div class="puzzle-card-svg-wrap">
                    ${svgMarkup}
                </div>
                <div class="puzzle-card-caption">${escapeHtml(p.name)}</div>
            </div>
        `;
    });

    tray.innerHTML = html;
}

function selectPuzzlePieceById(id) {
    const piece = puzzleUnplacedQueue.find(p => p.id === id);
    if (piece) {
        setActivePuzzlePiece(piece);
    }
}

function skipCurrentPuzzlePiece() {
    if (!puzzleUnplacedQueue || puzzleUnplacedQueue.length <= 1) return;
    const current = puzzleUnplacedQueue.shift();
    puzzleUnplacedQueue.push(current);
    setActivePuzzlePiece(puzzleUnplacedQueue[0]);
    renderPuzzleTray();
}

function hintPuzzleSlot() {
    if (!puzzleActivePiece || !puzzleActivePiece.geojson) return;
    const map = getMapObject();
    if (!map) return;

    puzzleHintsUsed++;
    puzzleMistakes++;

    try {
        const hintLayer = L.geoJSON(puzzleActivePiece.geojson, {
            style: {
                color: '#F59E0B',
                weight: 3.5,
                opacity: 0.95,
                fillColor: '#FEF3C7',
                fillOpacity: 0.65,
                dashArray: '4, 4'
            },
            interactive: false
        });
        hintLayer.addTo(map);

        if (puzzleActivePiece.centroid) {
            map.panTo([puzzleActivePiece.centroid[0], puzzleActivePiece.centroid[1]], { animate: true, duration: 0.5 });
        }

        showPuzzleFloatingMessage(`💡 Район «${escapeHtml(puzzleActivePiece.name)}» временно подсвечен золотым контуром!`, '#D97706');

        setTimeout(() => {
            try { map.removeLayer(hintLayer); } catch(e) {}
        }, 2200);
    } catch(err) {
        console.warn('Hint error:', err);
    }

    updatePuzzleProgress();
}

function updatePuzzleProgress() {
    const total = puzzleDistricts.length;
    const placed = puzzlePlacedDistricts.size;
    const percent = total > 0 ? Math.round((placed / total) * 100) : 0;

    const prgText = document.getElementById('puzzle-progress-text');
    const prgPct = document.getElementById('puzzle-percent-text');
    const prgBar = document.getElementById('puzzle-progress-bar');
    const misText = document.getElementById('puzzle-mistakes-text');
    const accText = document.getElementById('puzzle-accuracy-text');

    if (prgText) prgText.textContent = `Собрано: ${placed} из ${total}`;
    if (prgPct) prgPct.textContent = `${percent}%`;
    if (prgBar) prgBar.style.width = `${percent}%`;
    if (misText) misText.textContent = puzzleMistakes;

    const attempts = placed + puzzleMistakes;
    const accuracy = attempts > 0 ? Math.max(10, Math.round((placed / attempts) * 100)) : 100;
    if (accText) {
        accText.textContent = `${accuracy}%`;
        accText.style.color = accuracy >= 75 ? '#10B981' : accuracy >= 50 ? '#F59E0B' : '#EF4444';
    }
}

function startPuzzleTimer() {
    stopPuzzleTimer();
    const timerText = document.getElementById('puzzle-timer-text');
    puzzleTimerInterval = setInterval(() => {
        const sec = Math.floor((Date.now() - puzzleStartTime) / 1000);
        const mins = Math.floor(sec / 60);
        const remSec = sec % 60;
        const str = `${String(mins).padStart(2, '0')}:${String(remSec).padStart(2, '0')}`;
        if (timerText) timerText.textContent = `⏱ ${str}`;
    }, 1000);
}

function stopPuzzleTimer() {
    if (puzzleTimerInterval) {
        clearInterval(puzzleTimerInterval);
        puzzleTimerInterval = null;
    }
}

function showPuzzleFloatingMessage(msg, color = '#10B981') {
    let el = document.getElementById('puzzle-floating-notice');
    if (!el) {
        el = document.createElement('div');
        el.id = 'puzzle-floating-notice';
        el.style.cssText = 'position:fixed; top:60px; left:50%; transform:translateX(-50%); z-index:10000; padding:8px 18px; border-radius:20px; font-size:13px; font-weight:700; color:white; box-shadow:0 6px 20px rgba(0,0,0,0.25); transition:opacity 0.3s ease, transform 0.3s ease; pointer-events:none;';
        document.body.appendChild(el);
    }
    el.style.background = color;
    el.innerHTML = msg;
    el.style.opacity = '1';
    el.style.transform = 'translateX(-50%) translateY(0)';

    clearTimeout(el._timer);
    el._timer = setTimeout(() => {
        el.style.opacity = '0';
        el.style.transform = 'translateX(-50%) translateY(-10px)';
    }, 2200);
}

function finishPuzzleVictory() {
    stopPuzzleTimer();
    const timeSec = Math.floor((Date.now() - puzzleStartTime) / 1000);
    const mins = Math.floor(timeSec / 60);
    const secs = timeSec % 60;
    const timeStr = `${mins} мин. ${secs} сек.`;

    const total = puzzleDistricts.length;
    const attempts = total + puzzleMistakes;
    const accuracy = attempts > 0 ? Math.max(10, Math.round((total / attempts) * 100)) : 100;
    const studentInfo = getCurrentStudentInfo();

    puzzleToken = generatePuzzleToken(studentInfo, total, puzzleMistakes, timeSec);

    const statsContainer = document.getElementById('puzzle-victory-stats');
    if (statsContainer) {
        const studentLine = studentInfo 
            ? `<div style="font-size: 12.5px; color: #1E293B; margin-bottom: 8px; border-bottom: 1px solid #E2E8F0; padding-bottom: 6px;">
                 Студент: <b>${escapeHtml(studentInfo.name)}</b> (${escapeHtml(studentInfo.group)})
               </div>`
            : `<div style="font-size: 11.5px; color: #D97706; margin-bottom: 8px;">
                 ⚠️ Авторизуйтесь через меню для привязки к ведомости ЮФУ
               </div>`;

        statsContainer.innerHTML = `
            ${studentLine}
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 12.5px;">
                <div>🧩 Собрано районов: <b>${total} из ${total}</b> (100%)</div>
                <div>⏱ Затрачено времени: <b>${timeStr}</b></div>
                <div>❌ Допущено ошибок: <b style="color: ${puzzleMistakes === 0 ? '#10B981' : '#EF4444'}">${puzzleMistakes}</b></div>
                <div>🎯 Итоговая точность: <b style="color: #10B981">${accuracy}%</b></div>
            </div>
        `;
    }

    const tokenEl = document.getElementById('puzzle-token-display');
    if (tokenEl) tokenEl.textContent = puzzleToken;

    const modal = document.getElementById('puzzle-victory-modal');
    if (modal) modal.style.display = 'flex';

    savePuzzleResult(total, accuracy, timeStr, puzzleToken, puzzleMistakes);
}

function generatePuzzleToken(student, total, mistakes, timeSec) {
    const raw = `${student ? student.name : 'GUEST'}_${student ? student.group : 'SFEDU'}_${total}_${mistakes}_${timeSec}`;
    let hash = 0;
    for (let i = 0; i < raw.length; i++) {
        hash = ((hash << 5) - hash) + raw.charCodeAt(i);
        hash |= 0;
    }
    const h1 = Math.abs(hash).toString(16).toUpperCase().padStart(4, '0').slice(-4);
    const h2 = Math.abs((hash ^ 0x5A5A5A5A)).toString(16).toUpperCase().padStart(4, '0').slice(-4);
    const h3 = Math.abs((hash * 31)).toString(16).toUpperCase().padStart(4, '0').slice(-4);
    return `PUZZLE-${h1}-${h2}-${h3}`;
}

function copyPuzzleToken() {
    if (!puzzleToken) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(puzzleToken).then(() => {
            alert(`Токен сдачи скопирован в буфер обмена:\n${puzzleToken}`);
        }).catch(() => {
            prompt('Скопируйте ваш токен сдачи пазла:', puzzleToken);
        });
    } else {
        prompt('Скопируйте ваш токен сдачи пазла:', puzzleToken);
    }
}

function closePuzzleVictoryModal() {
    const modal = document.getElementById('puzzle-victory-modal');
    if (modal) modal.style.display = 'none';
}

function restartPuzzleMode() {
    closePuzzleVictoryModal();
    startPuzzleMode();
}

function savePuzzleResult(total, accuracy, timeStr, token, mistakes) {
    const student = getCurrentStudentInfo();
    const storageKey = getResultsStorageKey();
    const results = JSON.parse(localStorage.getItem(storageKey) || '[]');
    results.push({
        date: new Date().toLocaleString(),
        student: student ? student.name : 'Анонимно',
        group: student ? student.group : '-',
        type: `Пазл: Собери регион (${total} районов)`,
        score: total,
        maxScore: total,
        accuracy: accuracy,
        time_spent: timeStr,
        is_exam: false,
        exam_token: token,
        violations: mistakes,
        exam_status: mistakes === 0 ? 'Идеально' : 'Собрано'
    });
    localStorage.setItem(storageKey, JSON.stringify(results));

    if (student) {
        const submissionId = 'puzzle_' + Date.now() + '_' + crypto.randomUUID();
        const payload = {
            email: student.email,
            name: student.name,
            group: student.group,
            quiz_type: `Пазл: Собери регион (${total})`,
            region: window.currentRegionKey || null,
            mode: 'puzzle',
            score: total,
            max_score: total,
            accuracy: accuracy,
            time_spent: timeStr,
            is_exam: false,
            exam_token: token,
            violations: mistakes,
            exam_status: mistakes === 0 ? 'Идеально' : 'Собрано',
            teacher_id: currentSyncTeacherId || (student && student.teacher_id) || 'teacher-geo-01',
            submission_id: submissionId
        };
        enqueuePendingResult(payload);
        fetch('/api/results/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        }).then(response => {
            if (response.ok) dequeuePendingResult(submissionId);
        }).catch(() => {});
    }
}

function exitPuzzleMode(forceUiOnly = false) {
    if (!forceUiOnly && typeof DuelManager !== 'undefined' && DuelManager.active) {
        DuelManager.surrenderDuel();
        return;
    }
    stopPuzzleTimer();
    isPuzzleMode = false;
    currentQuiz = null;

    removePuzzleGhost();
    removePuzzleDropZone();
    closePuzzleVictoryModal();

        const map = getMapObject();
    if (map) {
        if (puzzleOutlineLayer) {
            try { map.removeLayer(puzzleOutlineLayer); } catch(e) {}
            puzzleOutlineLayer = null;
        }
        for (let id in puzzleSlotLayers) {
            try { map.removeLayer(puzzleSlotLayers[id]); } catch(e) {}
        }
        puzzleSlotLayers = {};

        puzzlePlacedMarkers.forEach(m => {
            try { map.removeLayer(m); } catch(e) {}
        });
        puzzlePlacedMarkers = [];
    }

        setBasemapVisible(true);
    restoreMapLayersAfterPuzzle();
    enablePopups();
    resetActiveHighlight(false);
    restoreAllLayers();
    resetMapView();

        const pm = document.getElementById('puzzle-mode');
    if (pm) pm.style.display = 'none';
    const nm = document.getElementById('normal-mode');
    if (nm) nm.style.display = 'block';

    setTimeout(setupDistrictClickListeners, 350);
}

function getDistrictNameById(id) {
    const d = puzzleDistricts.find(p => p.id === id);
    return d ? d.name : 'Район';
}

function prepareQuizUI(quizType, title, showHint = true, showBasemap = true) {
    currentQuiz = quizType;
    quizStartTime = Date.now();
    setBasemapVisible(showBasemap);
    closeInfoCard();
    clearMarkers();
    resetActiveHighlight();
    disablePopups();
    setQuizLayers(quizType);

    const normal = document.getElementById('normal-mode');
    const study = document.getElementById('study-mode');
    const quiz = document.getElementById('quiz-mode');
    const results = document.getElementById('results-mode');
    const qTitle = document.getElementById('quiz-title');
    const hintBtn = document.getElementById('hint-button');

    if (normal) normal.style.display = 'none';
    if (study) study.style.display = 'none';
    if (results) results.style.display = 'none';
    if (quiz) quiz.style.display = 'block';
    if (qTitle) qTitle.textContent = title;
    if (hintBtn) hintBtn.style.display = showHint ? 'block' : 'none';
}

function startDistrictQuiz() {
    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) exitHeatmapMode();
    const districts = getDistrictsData();
    if (!districts || districts.length < 2) {
        alert('Для запуска викторины по силуэтам требуется как минимум 2 территории в атласе.');
        return;
    }
    prepareQuizUI('district', 'Узнать территорию по силуэту', true, false);
    loadDistrictQuiz();
}

function startNeighborQuiz() {
    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) exitHeatmapMode();
    const neighbors = getNeighborsData();
    if (!neighbors || neighbors.filter(d => d.neighbors && d.neighbors.length >= 1).length === 0) {
        alert('Недостаточно данных о смежности территорий (соседях) для запуска викторины.');
        return;
    }
    prepareQuizUI('neighbor', 'Топология и соседи (тест)', false, false);
    loadNeighborQuiz();
}

function startCenterQuiz() {
    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) exitHeatmapMode();
    const centers = getCentersData();
    if (!centers || centers.length === 0) {
        alert('Недостаточно данных об административных центрах для запуска викторины.');
        return;
    }
    prepareQuizUI('center', 'Найти центр на карте', true, false);
    loadCenterQuiz();
}

function startRiverQuiz() {
    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) exitHeatmapMode();
    const rivers = getRiversData();
    if (!rivers || rivers.length < 1) {
        alert('В данном регионе нет рек в базе данных гидрографии');
        return;
    }
    restoreAllRiverStyles();
    prepareQuizUI('river', 'Определить реку по руслу', true, true);
    document.getElementById('hint-button').style.display = 'block';
    loadRiverQuiz();
}

function loadDistrictQuiz() {
    maxPossibleScore = totalQuestions;
    generateDistrictQuestions(getDistrictsData());
}

function generateDistrictQuestions(data) {
    quizData = [];
    const validData = data.filter(d => d.name && d.name.trim() !== '');
    if (!validData || validData.length === 0) return;
    for (let i = 0; i < totalQuestions; i++) {
        const correct = validData[Math.floor(Math.random() * validData.length)];
        const options = [correct.name];
        while (options.length < 4 && options.length < validData.length) {
            const wrong = validData[Math.floor(Math.random() * validData.length)];
            if (!options.includes(wrong.name)) {
                options.push(wrong.name);
            }
        }
        shuffleArray(options);
        quizData.push({
            type: 'district',
            correctAnswer: correct.name,
            options: options,
            hint: `Площадь: ~${Math.round(Math.random() * 2000 + 500)} км²`,
            districtName: correct.name
        });
    }
    showQuestion();
}

function loadCenterQuiz() {
    maxPossibleScore = totalQuestions * 3;
    generateCenterQuestions(getCentersData());
}

function generateCenterQuestions(data) {
    quizData = [];
    const validData = data.filter(d => d.name && d.name.trim() !== '');
    if (!validData || validData.length === 0) return;
    for (let i = 0; i < totalQuestions; i++) {
        const correct = validData[Math.floor(Math.random() * validData.length)];
        quizData.push({
            type: 'center',
            correctAnswer: correct.name,
            correctLat: correct.lat,
            correctLon: correct.lon,
            hint: `Статус поселения: ${correct.status || 'центр'}`,
            centerName: correct.name
        });
    }
    showQuestion();
}

function loadNeighborQuiz() {
    maxPossibleScore = totalQuestions;
    generateNeighborQuestions(getNeighborsData());
}

function generateNeighborQuestions(data) {
    quizData = [];
    const validPool = data.filter(d => d.name && d.name.trim() !== '' && d.neighbors && d.neighbors.length >= 1);
    const allNames = validPool.map(d => d.name);

    if (validPool.length === 0) {
        alert('Недостаточно данных о топологии');
        exitQuizDirectly();
        return;
    }

    for (let i = 0; i < totalQuestions; i++) {
        const current = validPool[Math.floor(Math.random() * validPool.length)];
        const neighbors = [...current.neighbors];
        shuffleArray(neighbors);
        
        let options = [];
        if (neighbors.length >= 3) {
            options = neighbors.slice(0, 3);
        } else {
            options = [...neighbors];
            while (options.length < 3) {
                const dummyNeighbor = allNames[Math.floor(Math.random() * allNames.length)];
                if (!options.includes(dummyNeighbor) && dummyNeighbor !== current.name) {
                    options.push(dummyNeighbor);
                }
            }
        }

        const nonNeighbors = allNames.filter(name => name !== current.name && !current.neighbors.includes(name));
        const wrongNeighbor = nonNeighbors.length > 0 
            ? nonNeighbors[Math.floor(Math.random() * nonNeighbors.length)] 
            : allNames[0];

        options.push(wrongNeighbor);
        shuffleArray(options);

        quizData.push({
            type: 'neighbor',
            districtName: current.name,
            correctAnswer: wrongNeighbor,
            options: options
        });
    }
    showQuestion();
}

function loadRiverQuiz() {
    maxPossibleScore = totalQuestions;
    generateRiverQuestions(getRiversData());
}

function generateRiverQuestions(data) {
    quizData = [];
    const validData = data.filter(d => d.name && d.name.trim() !== '');
    if (!validData || validData.length === 0) return;
    const questionsCount = Math.min(totalQuestions, validData.length);

    for (let i = 0; i < questionsCount; i++) {
        const correct = validData[i % validData.length];
        const options = [correct.name];
        while (options.length < 4 && options.length < validData.length) {
            const wrong = validData[Math.floor(Math.random() * validData.length)];
            if (!options.includes(wrong.name)) {
                options.push(wrong.name);
            }
        }
        shuffleArray(options);
        quizData.push({
            type: 'river',
            correctAnswer: correct.name,
            options: options,
            riverName: correct.name,
            hint: `Длина русла: ~${correct.length} км`
        });
    }
    shuffleArray(quizData);
    showQuestion();
}

function showQuestion() {
    if (currentQuestion >= quizData.length) {
        stopTimer();
        if (typeof DuelManager !== 'undefined' && (DuelManager.active || DuelManager.hasFinished)) {
            return;
        }
        showResults();
        return;
    }

    clearMarkers();
    resetActiveHighlight(currentQuiz === 'river');
    if (typeof saveActiveQuizDraft === 'function') {
        saveActiveQuizDraft();
    }

    const oldFeedback = document.getElementById('feedback');
    if (oldFeedback) oldFeedback.remove();

    const oldBtn = document.getElementById('confirm-button');
    if (oldBtn) oldBtn.remove();

    const question = quizData[currentQuestion];
    document.getElementById('current-question').textContent = currentQuestion + 1;
    document.getElementById('total-questions').textContent = quizData.length;
    const qTextEl = document.getElementById('question-text');
    const optionsContainer = document.getElementById('options-container');

    if (optionsContainer) optionsContainer.innerHTML = '';

        if (isExamMode) {
        const hintBtn = document.getElementById('hint-button');
        if (hintBtn) hintBtn.style.display = 'none';

        if (question.type === 'district' || question.type === 'neighbor') {
            setBasemapVisible(false);
            setQuizLayers('district');
        } else if (question.type === 'river') {
            setBasemapVisible(true);
            setQuizLayers('river');
            restoreAllRiverStyles();
        } else if (question.type === 'center') {
            setBasemapVisible(false);
            setQuizLayers('center');
        }
    }

    if (question.type === 'district') {
        qTextEl.textContent = 'Угадайте территорию по силуэту:';
        question.options.forEach(option => {
            const button = document.createElement('button');
            button.className = 'quiz-option';
            button.textContent = option;
            button.onclick = () => selectOption(button, option, question.correctAnswer);
            optionsContainer.appendChild(button);
        });
        highlightDistrictOnMapByName(question.districtName);

    } else if (question.type === 'neighbor') {
        qTextEl.textContent = `С какой территорией НЕ граничит ${question.districtName}?`;
        question.options.forEach(option => {
            const button = document.createElement('button');
            button.className = 'quiz-option';
            button.textContent = option;
            button.onclick = () => selectOption(button, option, question.correctAnswer);
            optionsContainer.appendChild(button);
        });
        highlightDistrictOnMapByName(question.districtName);

    } else if (question.type === 'river') {
        qTextEl.textContent = 'Какая река подсвечена на карте?';
        question.options.forEach(option => {
            const button = document.createElement('button');
            button.className = 'quiz-option';
            button.textContent = option;
            button.onclick = () => selectOption(button, option, question.correctAnswer);
            optionsContainer.appendChild(button);
        });
        highlightRiverOnMapByName(question.riverName);

    } else if (question.type === 'center') {
        qTextEl.textContent = `Найдите на карте: ${question.correctAnswer}`;
        if (optionsContainer) {
            optionsContainer.innerHTML = '<div class="center-quiz-instruction">Кликните на карту в точке нахождения объекта<br><span>до 15 км: +3 очка | до 40 км: +2 | до 100 км: +1</span></div>';
        }
        window.currentQuestionData = question;
        setupMapClickListener(question);
    }

    const hintC = document.getElementById('hint-container');
    if (hintC) hintC.style.display = 'none';
    selectedOption = null;
    startTimer();
}

function selectOption(button, selected, correct) {
    document.querySelectorAll('.quiz-option').forEach(opt => {
        opt.classList.remove('selected');
    });
    button.classList.add('selected');
    selectedOption = selected;
    showConfirmButton();
}

function showConfirmButton() {
    const optionsContainer = document.getElementById('options-container');
    if (!optionsContainer) return;
    const oldButton = document.getElementById('confirm-button');
    if (oldButton) oldButton.remove();

    const confirmButton = document.createElement('button');
    confirmButton.textContent = '✓ Подтвердить ответ';
    confirmButton.className = 'btn btn-primary btn-block btn-confirm';
    confirmButton.onclick = checkAnswer;
    confirmButton.id = 'confirm-button';
    optionsContainer.appendChild(confirmButton);
}

function checkAnswer() {
    if (!selectedOption && currentQuiz !== 'center') {
        alert('Пожалуйста, выберите вариант ответа!');
        return;
    }
    stopTimer();
    const question = quizData[currentQuestion];
    const isCorrect = selectedOption === question.correctAnswer;
    
    document.querySelectorAll('.quiz-option').forEach(opt => {
        if (opt.textContent === question.correctAnswer) {
            opt.classList.add('correct');
        }
        if (opt.textContent === selectedOption && !isCorrect) {
            opt.classList.add('incorrect');
        }
        opt.disabled = true;
    });

    const oldButton = document.getElementById('confirm-button');
    if (oldButton) oldButton.remove();

    const defaultDistrictStyle = {
        color: '#2E8B57',
        weight: 2,
        fillColor: '#90EE90',
        fillOpacity: 0.25,
        dashArray: '5, 5'
    };

    let delay = 1800;

    if (isCorrect) {
        score++;
        showFeedback('Правильно!', 'success');

        // При правильном ответе (district, neighbor) подсвечиваем полигон зеленым и немного приближаем камеру
        if (question.type === 'district' || question.type === 'neighbor') {
            const correctName = question.correctAnswer || question.districtName;
            const correctLayer = findDistrictLayerByName(correctName);

            if (correctLayer) {
                try {
                    correctLayer.setStyle({
                        color: '#10B981',
                        weight: 4,
                        fillColor: '#10B981',
                        fillOpacity: 0.65,
                        dashArray: null
                    });
                    if (correctLayer.bringToFront) correctLayer.bringToFront();
                } catch(e) {}

                const map = getMapObject();
                if (map && typeof correctLayer.getBounds === 'function') {
                    try {
                        const bounds = correctLayer.getBounds();
                        if (bounds && (!bounds.isValid || bounds.isValid())) {
                            if (typeof map.flyToBounds === 'function') {
                                map.flyToBounds(bounds, { padding: [50, 50], maxZoom: 10, duration: 0.8 });
                            } else {
                                map.fitBounds(bounds, { animate: true, padding: [50, 50], maxZoom: 10 });
                            }
                        }
                    } catch(e) {}
                }

                delay = 2200;
                setTimeout(() => {
                    try {
                        correctLayer.setStyle(defaultDistrictStyle);
                    } catch(e) {}
                }, 2050);
            }
        }
    } else {
        showFeedback(`Неправильно! Ответ: ${question.correctAnswer}`, 'error');

        const problematicName = question.correctAnswer || question.districtName || question.riverName;
        if (problematicName) {
            currentSessionMistakes.push(problematicName);
        }
        if (Array.isArray(currentSessionMistakesDetails)) {
            currentSessionMistakesDetails.push({
                type: question.type || 'district',
                targetName: problematicName,
                correctAnswer: question.correctAnswer || question.districtName || question.riverName,
                studentAnswer: selectedOption || 'Не выбран',
                questionText: question.text || question.prompt || '',
                questionIndex: currentQuestion + 1,
                districtName: question.districtName || question.correctAnswer
            });
        }

        // При ошибке: полигон ошибки — красный (#EF4444), полигон правильного ответа — зеленый (#10B981)
        if (question.type === 'district' || question.type === 'neighbor') {
            const wrongLayer = findDistrictLayerByName(selectedOption);
            const correctName = question.correctAnswer || question.districtName;
            const correctLayer = findDistrictLayerByName(correctName);

            const layersToRestore = [];

            if (wrongLayer) {
                try {
                    layersToRestore.push({
                        layer: wrongLayer,
                        style: defaultDistrictStyle
                    });
                    wrongLayer.setStyle({
                        color: '#EF4444',
                        weight: 4,
                        fillColor: '#EF4444',
                        fillOpacity: 0.65,
                        dashArray: null
                    });
                    if (wrongLayer.bringToFront) wrongLayer.bringToFront();
                } catch(e) {}
            }

            if (correctLayer) {
                try {
                    layersToRestore.push({
                        layer: correctLayer,
                        style: defaultDistrictStyle
                    });
                    correctLayer.setStyle({
                        color: '#10B981',
                        weight: 4,
                        fillColor: '#10B981',
                        fillOpacity: 0.65,
                        dashArray: null
                    });
                    if (correctLayer.bringToFront) correctLayer.bringToFront();
                } catch(e) {}
            }

            // Авто-зум камеры: объединяем bounds обоих полигонов (красного и зеленого)
            const map = getMapObject();
            if (map) {
                try {
                    let combinedBounds = null;
                    const wrongBounds = (wrongLayer && typeof wrongLayer.getBounds === 'function') ? wrongLayer.getBounds() : null;
                    const correctBounds = (correctLayer && typeof correctLayer.getBounds === 'function') ? correctLayer.getBounds() : null;

                    if (wrongBounds && correctBounds) {
                        combinedBounds = L.latLngBounds(wrongBounds).extend(correctBounds);
                    } else if (wrongBounds) {
                        combinedBounds = wrongBounds;
                    } else if (correctBounds) {
                        combinedBounds = correctBounds;
                    }

                    if (combinedBounds && (!combinedBounds.isValid || combinedBounds.isValid())) {
                        const zoomOpts = {
                            padding: [60, 60],
                            maxZoom: 9,
                            duration: 1.2
                        };
                        if (typeof map.flyToBounds === 'function') {
                            map.flyToBounds(combinedBounds, zoomOpts);
                        } else {
                            map.fitBounds(combinedBounds, { animate: true, padding: [60, 60], maxZoom: 9 });
                        }
                    }
                } catch(e) {
                    console.error('Error zooming to combined bounds:', e);
                }
            }

            if (layersToRestore.length > 0) {
                delay = 3200;
                setTimeout(() => {
                    layersToRestore.forEach(item => {
                        try { item.layer.setStyle(item.style); } catch(e) {}
                    });
                }, 3050);
            }
        }
    }
    updateScore();
    setTimeout(() => {
        currentQuestion++;
        showQuestion();
    }, delay);
}

function setupMapClickListener(question) {
    const map = getMapObject();
    if (!map) return;

    if (!map.getPane('centerClickPane')) {
        const pane = map.createPane('centerClickPane');
        pane.style.zIndex = '650';
    }
    const markerPane = map.getPane('markerPane');
    if (markerPane) {
        markerPane.style.pointerEvents = 'none';
    }
    if (!window._centerClickRenderer) {
        window._centerClickRenderer = L.svg({ pane: 'centerClickPane' });
    }

    if (window._clickBlocker) {
        try { map.removeLayer(window._clickBlocker); } catch(e) {}
        window._clickBlocker = null;
    }

    window._clickBlocker = L.rectangle(
        [[-90, -180], [90, 180]],
        {
            pane: 'centerClickPane',
            renderer: window._centerClickRenderer,
            color: 'transparent',
            fillColor: 'transparent',
            fillOpacity: 0,
            weight: 0,
            interactive: true
        }
    ).addTo(map);

    window._clickHandler = function(e) {
        handleMapClick(e.latlng.lat, e.latlng.lng, question);
    };

    window._clickBlocker.on('click', window._clickHandler);
}

function handleMapClick(lat, lon, question) {
    stopTimer();
    if (typeof DuelManager !== 'undefined' && DuelManager.active && DuelManager.mode === 'center') {
        const map = getMapObject();
        if (window._clickBlocker && map) {
            window._clickBlocker.off('click', window._clickHandler);
            map.removeLayer(window._clickBlocker);
            window._clickBlocker = null;
            window._clickHandler = null;
        }
        DuelManager.submitCenterAnswer(currentQuestion, null, null, question.correctAnswer || question.name, lat, lon);
        showFeedback('Ответ отправлен. Ожидайте расчёта сервера.', 'success');
        return;
    }
    const correctLat = question.correctLat;
    const correctLon = question.correctLon;

    const distance = calculateDistance(lat, lon, correctLat, correctLon);
    let pointsAwarded = 0;
    let message = '';
    let badgeType = 'error';

    if (distance <= 15) {
        pointsAwarded = 3;
        message = `Идеально! (${distance.toFixed(0)} км) +3 очка!`;
        badgeType = 'success';
        window._consecutiveSniperCount = (window._consecutiveSniperCount || 0) + 1;
        if (window._consecutiveSniperCount >= 3) {
            unlockAchievement('sniper');
        }
    } else {
        window._consecutiveSniperCount = 0;
    }
    if (distance <= 15) {
        // already handled
    } else if (distance <= 40) {
        pointsAwarded = 2;
        message = `Хорошо! (${distance.toFixed(0)} км) +2 очка!`;
        badgeType = 'success';
    } else if (distance <= 100) {
        pointsAwarded = 1;
        message = `Близко (${distance.toFixed(0)} км) +1 очко!`;
        badgeType = 'success';
    } else {
        pointsAwarded = 0;
        message = `Мимо! (${distance.toFixed(0)} км от цели)`;
        badgeType = 'error';
        const centerName = question.correctAnswer || question.name;
        if (centerName) {
            currentSessionMistakes.push(centerName);
        }
    }

    if (distance > 15) {
        const centerName = question.correctAnswer || question.name;
        if (centerName && !currentSessionMistakes.includes(centerName)) {
            currentSessionMistakes.push(centerName);
        }
    }

    if (distance > 15 && Array.isArray(currentSessionMistakesDetails)) {
        const centerName = question.correctAnswer || question.name;
        currentSessionMistakesDetails.push({
            type: 'center',
            targetName: centerName,
            correctAnswer: centerName,
            studentAnswer: `Клик (${Math.round(distance)} км от цели)`,
            studentLat: lat,
            studentLon: lon,
            correctLat: correctLat,
            correctLon: correctLon,
            distanceKm: Math.round(distance),
            pointsAwarded: pointsAwarded,
            questionIndex: currentQuestion + 1
        });
    }

    if (window._centerNextQuestionTimer) {
        clearTimeout(window._centerNextQuestionTimer);
        window._centerNextQuestionTimer = null;
    }

    score += pointsAwarded;

    const inDuelCenter = typeof DuelManager !== 'undefined' && DuelManager.active;
    if (inDuelCenter) {
        DuelManager.submitCenterAnswer(currentQuestion, pointsAwarded, distance, question.correctAnswer || question.name, lat, lon);
    }
    if (typeof saveActiveQuizDraft === 'function' && !inDuelCenter) {
        saveActiveQuizDraft();
    }

    clearMarkers();

    const map = getMapObject();
    if (map && map.getPane('markerPane')) {
        map.getPane('markerPane').style.pointerEvents = '';
    }
    if (window._clickBlocker) {
        try {
            if (window._clickHandler) {
                window._clickBlocker.off('click', window._clickHandler);
            }
            map.removeLayer(window._clickBlocker);
        } catch(e) {}
        window._clickBlocker = null;
        window._clickHandler = null;
    }

    const markerColor = pointsAwarded > 0 ? '#10B981' : '#EF4444';

    clickMarker = L.circleMarker([lat, lon], {
        radius: 9,
        color: markerColor,
        fillColor: markerColor,
        fillOpacity: 0.8,
        weight: 2
    }).addTo(map);

    resultMarker = L.circleMarker([correctLat, correctLon], {
        radius: 8,
        color: '#2563EB',
        fillColor: '#2563EB',
        fillOpacity: 0.5,
        weight: 2,
        dashArray: '4, 4'
    }).addTo(map);

    resultLine = L.polyline([[lat, lon], [correctLat, correctLon]], {
        color: markerColor,
        weight: 2.5,
        opacity: 0.8,
        dashArray: '5, 8'
    }).addTo(map);

    map.fitBounds([
        [Math.min(lat, correctLat) - 0.5, Math.min(lon, correctLon) - 0.5],
        [Math.max(lat, correctLat) + 0.5, Math.max(lon, correctLon) + 0.5]
    ]);

    showFeedback(message, badgeType);
    updateScore();

    if (inDuelCenter) {
        DuelManager.showCenterRoundAnsweredState(currentQuestion, pointsAwarded, distance);
    } else {
        window._centerNextQuestionTimer = setTimeout(() => {
            window._centerNextQuestionTimer = null;
            currentQuestion++;
            showQuestion();
        }, 2600);
    }
}

function calculateDistance(lat1, lon1, lat2, lon2) {
    const R = 6371;
    const dLat = (lat2 - lat1) * Math.PI / 180;
    const dLon = (lon2 - lon1) * Math.PI / 180;
    const a =
        Math.sin(dLat/2) * Math.sin(dLat/2) +
        Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
        Math.sin(dLon/2) * Math.sin(dLon/2);
    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
    return R * c;
}

function showFeedback(message, type) {
    const container = document.getElementById('options-container');
    if (!container) return;
    const oldFeedback = document.getElementById('feedback');
    if (oldFeedback) oldFeedback.remove();

    const feedback = document.createElement('div');
    feedback.className = `feedback-box ${type}`;
    feedback.textContent = message;
    feedback.id = 'feedback';
    container.appendChild(feedback);
}

function showHint() {
    if (isExamMode) return;
    const question = quizData[currentQuestion];
    if (question && question.hint) {
        const ht = document.getElementById('hint-text');
        const hc = document.getElementById('hint-container');
        if (ht) ht.textContent = question.hint;
        if (hc) hc.style.display = 'block';
    }
}

function updateScore() {
    const scoreEl = document.getElementById('score');
    const accEl = document.getElementById('accuracy');
    if (scoreEl) scoreEl.textContent = score;
    const currentMax = currentQuiz === 'center' ? (currentQuestion + 1) * 3 : (currentQuestion + 1);
    const accuracy = currentMax > 0 ? Math.round((score / currentMax) * 100) : 0;
    if (accEl) accEl.textContent = `Эффективность: ${accuracy}%`;
}

function normalizeDistrictName(str) {
    if (!str) return '';
    let s = str.toString().toLowerCase().trim();
    let isDistrict = s.includes('район') || s.includes('р-н');
    let isCity = s.includes('город') || s.includes('округ') || s.includes('г.');

    let clean = s.replace('городской округ', '')
                 .replace('район', '')
                 .replace('р-н', '')
                 .replace('г.', '')
                 .replace(/[^a-zа-яё0-9]/gi, '')
                 .trim();

    if (isDistrict) return clean + '_raion';
    if (isCity) return clean + '_city';
    return clean;
}

function findDistrictLayerByName(districtName) {
    const map = getMapObject();
    if (!map || !districtName) return null;

    const targetNorm = normalizeDistrictName(districtName);
    const targetSimple = districtName.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
    let targetLayer = null;

    map.eachLayer(function(layer) {
        if (layer.feature && layer.feature.properties && !targetLayer) {
            const props = layer.feature.properties;
            if (props.is_district_layer !== 1) return;
            const pName = props.display_name || props.NAME_1 || props.NAME_RU || props.NAME || '';
            if (normalizeDistrictName(pName) === targetNorm) {
                targetLayer = layer;
            }
        }
    });

    if (!targetLayer) {
        map.eachLayer(function(layer) {
            if (layer.feature && layer.feature.properties && !targetLayer) {
                const props = layer.feature.properties;
                if (props.is_district_layer !== 1) return;
                const pName = (props.display_name || props.NAME_1 || props.NAME_RU || props.NAME || '').toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
                if (pName === targetSimple || pName.includes(targetSimple) || targetSimple.includes(pName)) {
                    targetLayer = layer;
                }
            }
        });
    }

    return targetLayer;
}

function highlightDistrictOnMapByName(districtName) {
    const map = getMapObject();
    if (!map) return;

    resetActiveHighlight();
    const targetLayer = findDistrictLayerByName(districtName);

    if (targetLayer) {
        highlightedDistrictLayer = targetLayer;
        try {
            targetLayer.setStyle({
                color: '#F59E0B',
                weight: 4,
                fillColor: '#F59E0B',
                fillOpacity: 0.5,
                dashArray: null
            });
            map.fitBounds(targetLayer.getBounds(), { maxZoom: 9, padding: [50, 50] });
        } catch(e) {}
    }
}

function highlightRiverOnMapByName(riverName) {
    const map = getMapObject();
    if (!map) return;

    resetActiveHighlight(true);
    const target = riverName.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');

    let targetGroup = L.featureGroup();
    highlightedRiverLayers = [];

    map.eachLayer(function(layer) {
        if (layer.feature && layer.feature.geometry) {
            const gType = layer.feature.geometry.type || '';
            if (gType.includes('LineString')) {
                const props = layer.feature.properties || {};
                const pName = (props.clean_name || props.display_name || props.name || props.NAME_RU || '').toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
                if (pName && pName === target) {
                    highlightedRiverLayers.push(layer);
                    try {
                        layer.setStyle({
                            color: '#EF4444',
                            weight: 5,
                            opacity: 1.0
                        });
                        targetGroup.addLayer(layer);
                    } catch(e) {}
                }
            }
        }
    });

    if (highlightedRiverLayers.length > 0) {
        try {
            map.fitBounds(targetGroup.getBounds(), {padding: [40, 40]});
        } catch(e) {}
    }
}

function formatShortChartName(name, fallback = '') {
    if (!name) return fallback;
    let s = name.toString()
                .replace(/^городской округ\s+/i, '')
                .replace(/^город\s+/i, '')
                .replace(/^г\.\s*/i, '')
                .replace(/^Республика\s+/i, '')
                .replace(/\s+район$/i, '')
                .replace(/\s+область$/i, ' обл.')
                .replace(/\s+край$/i, ' кр.')
                .replace(/\s+АОк$/i, ' АО')
                .replace(/\s+АОб$/i, ' АО')
                .replace(/\|.*$/i, '')
                .trim();
    if (!s) s = name.toString().trim();
    if (s.length > 14) {
        return s.slice(0, 13).trim() + '…';
    }
    return s;
}

function findNeighborData(neighborName) {
    if (!neighborName) return null;
    const targetNorm = normalizeDistrictName(neighborName);
    const targetSimple = neighborName.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
    let found = EMBEDDED_NEIGHBORS.find(d => normalizeDistrictName(d.name) === targetNorm);
    if (!found) {
        found = EMBEDDED_NEIGHBORS.find(d => {
            let s = d.name.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
            return s === targetSimple || s.includes(targetSimple) || targetSimple.includes(s);
        });
    }
    return found;
}

window._currentDistrictForChart = null;
window._currentChartMetric = 'area';
window._districtChartInstance = null;

function renderDistrictMetricChart(metric) {
    window._currentChartMetric = 'area';
    const district = window._currentDistrictForChart;
    if (!district) return;

    const btnArea = document.getElementById('btn-chart-area');
    if (btnArea) btnArea.classList.add('active');

    let totalArea = 0, countArea = 0;
    EMBEDDED_NEIGHBORS.forEach(d => {
        if (d.area && d.area > 0) { totalArea += d.area; countArea++; }
    });
    const avgArea = countArea > 0 ? Math.round(totalArea / countArea) : 0;

    let topNeighbor = null;
    let maxNeighborVal = -1;
    if (district.neighbors && Array.isArray(district.neighbors)) {
        district.neighbors.forEach(nName => {
            const nData = findNeighborData(nName);
            if (nData) {
                const rawVal = nData.area || 0;
                if (rawVal > maxNeighborVal) {
                    maxNeighborVal = rawVal;
                    topNeighbor = nData;
                }
            }
        });
    }

    let leader = null;
    let maxLeaderVal = -1;
    EMBEDDED_NEIGHBORS.forEach(d => {
        const rawVal = d.area || 0;
        if (rawVal > maxLeaderVal) {
            maxLeaderVal = rawVal;
            leader = d;
        }
    });

    const canvas = document.getElementById('district-chart');
    if (!canvas || typeof Chart === 'undefined') return;

    if (window._districtChartInstance) {
        try { window._districtChartInstance.destroy(); } catch(e) {}
        window._districtChartInstance = null;
    }

    const currentVal = district.area || 0;
    const avgVal = avgArea;
    const neighborVal = (topNeighbor && maxNeighborVal > 0) ? Math.round(maxNeighborVal) : 0;
    const leaderVal = (leader && maxLeaderVal > 0) ? Math.round(maxLeaderVal) : 0;
    const unit = ' км²';
    const label = 'Площадь (км²)';

        const labelSelected = formatShortChartName(district.name, 'Выбран');
    const labelAvg = 'В среднем';
    const labelNeighbor = topNeighbor ? formatShortChartName(topNeighbor.name, 'Сосед') : 'Нет соседа';
    const labelLeader = leader ? formatShortChartName(leader.name, 'Лидер') : 'Лидер';

        const bgColors = ['#3B82F6', '#CBD5E1', '#F59E0B', '#8B5CF6'];
    const borderColors = ['#2563EB', '#94A3B8', '#D97706', '#7C3AED'];

    const statBox = document.getElementById('district-chart-stat');
    if (statBox && avgVal > 0 && currentVal > 0) {
        const diff = Math.round(((currentVal - avgVal) / avgVal) * 100);
        let diffHtml = diff > 0
            ? `<span style="color: #059669; font-weight: 700;">▲ На ${diff}% выше среднего</span>`
            : diff < 0
                ? `<span style="color: #D97706; font-weight: 700;">▼ На ${Math.abs(diff)}% ниже среднего</span>`
                : `<span style="color: #475569; font-weight: 600;">Соответствует среднему</span>`;

        let extraNote = '';
        if (leader && currentVal >= leaderVal && leaderVal > 0) {
            extraNote = ` &bull; <span style="color: #8B5CF6; font-weight: 700;">🏆 Лидер карты</span>`;
        } else if (topNeighbor && currentVal > neighborVal && neighborVal > 0) {
            extraNote = ` &bull; <span style="color: #2563EB; font-weight: 600;">Выше соседей</span>`;
        }
        statBox.innerHTML = diffHtml + extraNote;
    } else if (statBox) {
        statBox.innerHTML = '';
    }

    window._districtChartInstance = new Chart(canvas, {
        type: 'bar',
        data: {
            labels: [labelSelected, labelAvg, labelNeighbor, labelLeader],
            datasets: [{
                label: label,
                data: [currentVal, avgVal, neighborVal, leaderVal],
                backgroundColor: bgColors,
                borderColor: borderColors,
                borderWidth: 1.5,
                borderRadius: 5,
                barThickness: 18,
                maxBarThickness: 22
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: { duration: 300 },
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        title: function(items) {
                            if (!items || !items.length) return '';
                            const idx = items[0].dataIndex;
                            if (idx === 0) return '📍 Выбран: ' + district.name;
                            if (idx === 1) return '📊 Среднее по региону';
                            if (idx === 2) return '👥 Крупнейший сосед: ' + (topNeighbor ? topNeighbor.name : '—');
                            if (idx === 3) return '🏆 Абсолютный лидер: ' + (leader ? leader.name : '—');
                            return '';
                        },
                        label: function(ctx) {
                            return ' ' + ctx.raw.toLocaleString('ru-RU') + unit;
                        }
                    }
                }
            },
            scales: {
                y: {
                    beginAtZero: true,
                    ticks: {
                        font: { size: 9 },
                        color: '#64748B'
                    },
                    grid: { color: '#F1F5F9' }
                },
                x: {
                    ticks: {
                        font: { size: 9, weight: '600' },
                        color: '#334155',
                        maxRotation: 28,
                        minRotation: 0,
                        autoSkip: false
                    },
                    grid: { display: false }
                }
            }
        }
    });
}

function normalizeOktmo8(raw) {
    const digits = String(raw || '').replace(/\D/g, '');
    return digits.length >= 8 ? digits.slice(0, 8) : '';
}

function resolveDistrictOktmo(districtName, explicitOktmo) {
    const direct = normalizeOktmo8(explicitOktmo);
    if (direct) return direct;

    if (!window._districtOktmoByName) {
        window._districtOktmoByName = {};
        const map = getMapObject();
        if (map && typeof map.eachLayer === 'function') {
            map.eachLayer(function(layer) {
                const props = layer && layer.feature && layer.feature.properties;
                if (!props || !props.oktmo) return;
                const ok8 = normalizeOktmo8(props.oktmo);
                const nm = props.display_name || props.NAME_RU || props.NAME_1 || props.NAME;
                if (ok8 && nm) {
                    window._districtOktmoByName[normalizeDistrictName(nm)] = ok8;
                }
            });
        }
    }
    return window._districtOktmoByName[normalizeDistrictName(districtName)] || '';
}

function showDistrictInfoCard(districtName, explicitOktmo) {
    const targetNorm = normalizeDistrictName(districtName);
    const targetSimple = districtName.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');

    let district = EMBEDDED_NEIGHBORS.find(d => normalizeDistrictName(d.name) === targetNorm);
    if (!district) {
        district = EMBEDDED_NEIGHBORS.find(d => {
            let s = d.name.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
            return s === targetSimple || s.includes(targetSimple) || targetSimple.includes(s);
        });
    }

    if (!district) return;

    const card = document.getElementById('district-info-card');
    if (!card) return;

    highlightDistrictOnMapByName(district.name);
    window._currentDistrictForChart = district;
    const oktmo8 = resolveDistrictOktmo(district.name, explicitOktmo);
    const regionCfg = getPassportRegionConfig(oktmo8);
    const analyticsRegion = regionCfg ? (oktmo8.startsWith('60') ? 'rostov' : (oktmo8.startsWith('03') ? 'krasnodar' : '')) : '';
    const passportBtnHtml = regionCfg
        ? `<button type="button" id="btn-open-passport" class="passport-trigger-btn" onclick="openTerritoryPassport('${oktmo8}', '${escapeHtml(district.center || '')}')">📋 Географический паспорт</button>`
        : '';
    const analyticsLinkHtml = (analyticsRegion && oktmo8)
        ? `<a href="/analytics?region=${encodeURIComponent(analyticsRegion)}&oktmo=${encodeURIComponent(oktmo8)}" class="passport-trigger-btn" style="text-decoration:none;display:inline-flex;align-items:center;justify-content:center;gap:6px;margin-top:6px;">📊 Исследовать показатели территории</a>`
        : '';

    const neighborsHtml = district.neighbors && district.neighbors.length > 0 
        ? district.neighbors.map(n => `<span class="neighbor-tag" onclick="showDistrictInfoCard('${escapeHtml(n)}')">${escapeHtml(n)}</span>`).join('')
        : '<em>Нет смежных границ</em>';

    card.innerHTML = `
        <div class="info-card-header">
            <strong>${escapeHtml(district.name)}</strong>
            <button onclick="closeInfoCard()" class="close-card-btn">&times;</button>
        </div>
        <div class="info-card-body">
            <div class="info-row"><span>Центр:</span><strong>${escapeHtml(district.center)}</strong></div>
            <div class="info-row"><span>Площадь:</span><strong>~${escapeHtml(district.area)} км²</strong></div>
            <div class="info-row"><span>Статистика:</span><strong>${regionCfg ? 'В паспорте и аналитике' : 'Нет проверенных данных'}</strong></div>
            ${passportBtnHtml}
            ${analyticsLinkHtml}
            ${(analyticsRegion && oktmo8) ? `<a href="/timeline?region=${encodeURIComponent(analyticsRegion)}&oktmo=${encodeURIComponent(oktmo8)}" class="passport-trigger-btn" style="text-decoration:none;display:inline-flex;align-items:center;justify-content:center;gap:6px;">⏳ Динамика территории</a>` : ''}
            ${(analyticsRegion && oktmo8) ? `<a href="/studio?region=${encodeURIComponent(analyticsRegion)}&oktmo=${encodeURIComponent(oktmo8)}&source=history" class="passport-trigger-btn" style="text-decoration:none;display:inline-flex;align-items:center;justify-content:center;gap:6px;">🎨 Создать тематическую карту</a>` : ''}
            ${(analyticsRegion && oktmo8) ? `<a href="/laboratory?region=${encodeURIComponent(analyticsRegion)}&oktmo=${encodeURIComponent(oktmo8)}" class="passport-trigger-btn" style="text-decoration:none;display:inline-flex;align-items:center;justify-content:center;gap:6px;">🧪 Открыть в Лаборатории</a>` : ''}
            <div style="margin-top: 8px;">
                <span style="color: #64748B; font-size: 11px; font-weight: 600;">Граничит с:</span>
                <div style="margin-top: 4px; display: flex; flex-wrap: wrap;">${neighborsHtml}</div>
            </div>
            <div style="margin-top: 10px; padding-top: 8px; border-top: 1px solid #CBD5E1;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <span style="font-size: 10.5px; font-weight: 700; color: #475569; text-transform: uppercase;">📊 Сравнение площади:</span>
                    <div class="chart-tab-group">
                        <button type="button" id="btn-chart-area" onclick="renderDistrictMetricChart('area')" class="chart-tab active">📐 Площадь</button>
                    </div>
                </div>
                <div style="display: flex; justify-content: space-between; font-size: 9px; color: #64748B; margin-bottom: 4px; padding: 0 4px;">
                    <span><span style="display:inline-block;width:7px;height:7px;background:#3B82F6;border-radius:2px;margin-right:3px;"></span>Выбран</span>
                    <span><span style="display:inline-block;width:7px;height:7px;background:#CBD5E1;border-radius:2px;margin-right:3px;"></span>Среднее</span>
                    <span><span style="display:inline-block;width:7px;height:7px;background:#F59E0B;border-radius:2px;margin-right:3px;"></span>Сосед</span>
                    <span><span style="display:inline-block;width:7px;height:7px;background:#8B5CF6;border-radius:2px;margin-right:3px;"></span>Лидер</span>
                </div>
                <div style="position: relative; height: 145px; width: 100%;">
                    <canvas id="district-chart"></canvas>
                </div>
                <div id="district-chart-stat" style="margin-top: 5px; font-size: 10.5px; text-align: center; color: #64748B;">
                </div>
            </div>
        </div>
    `;
    card.style.display = 'block';
    setTimeout(() => {
        try { card.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (_) {}
        renderDistrictMetricChart('pop');
    }, 40);
}

function closeInfoCard() {
    const card = document.getElementById('district-info-card');
    if (card) card.style.display = 'none';
    if (window._districtChartInstance) {
        try { window._districtChartInstance.destroy(); } catch(e) {}
        window._districtChartInstance = null;
    }
    window._currentDistrictForChart = null;
    resetActiveHighlight();
}

function setupDistrictClickListeners() {
    const map = getMapObject();
    if (!map) {
        setTimeout(setupDistrictClickListeners, 400);
        return;
    }

    map.eachLayer(function(layer) {
        if (layer.feature && layer.feature.properties) {
            const props = layer.feature.properties;
            const name = props.display_name || props.NAME_1 || props.NAME_RU || props.NAME || props.REGION_NAM || props.NM_RU;
            if (name && (layer.feature.geometry.type.includes('Polygon'))) {
                layer.off('click');
                layer.on('click', function(e) {
                    if (typeof _heatmapActive !== 'undefined' && _heatmapActive) {
                        const layerName = props.display_name || props.NAME_RU || props.NAME_1 || props.NAME || name;
                        showHeatmapPopup(layerName, e.latlng);
                        return;
                    }
                    if (currentQuiz === null) {
                        showDistrictInfoCard(name, props.oktmo || '');
                    }
                });
            }
        }
    });

    if (!map._gaCenterPopupBound) {
        map._gaCenterPopupBound = true;
        map.on('popupopen', (ev) => {
            if (currentQuiz !== null) return;
            const el = ev?.popup?.getElement?.();
            if (!el) return;
            const txt = (el.textContent || '').trim();
            if (!txt) return;
            const hit = (EMBEDDED_NEIGHBORS || []).find((d) => d.center && txt.includes(d.center));
            if (hit) showDistrictInfoCard(hit.name);
        });
    }
}

function generateExamToken(studentInfo, sc, maxSc, st, violations) {
    const emailOrName = studentInfo ? (studentInfo.name || studentInfo.email) : 'SFEDU_STUDENT';
    const nowStr = new Date().toISOString().slice(0, 16);
    let raw = `${emailOrName}|${nowStr}|${sc}/${maxSc}|${st}|v${violations}|sfedu_geo_2026`;
    
    let hash = 0;
    for (let i = 0; i < raw.length; i++) {
        hash = ((hash << 5) - hash) + raw.charCodeAt(i);
        hash |= 0;
    }
    const h1 = Math.abs(hash).toString(16).toUpperCase().padStart(4, '0').slice(-4);
    const h2 = Math.abs((hash ^ 0x5A5A5A5A)).toString(16).toUpperCase().padStart(4, '0').slice(-4);
    const h3 = (Math.abs(sc * 31 + maxSc * 17 + violations * 97 + 103) % 256).toString(16).toUpperCase().padStart(2, '0');
    
    return `EXAM-${h1}-${h2}-${h3}`;
}

function copyExamToken(token) {
    if (!token) {
        const el = document.getElementById('exam-token-display');
        token = el ? el.textContent.trim() : '';
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(token).then(() => {
            alert(`Код ${token} скопирован в буфер обмена!`);
        }).catch(() => {
            prompt('Скопируйте ваш экзаменационный код:', token);
        });
    } else {
        prompt('Скопируйте ваш экзаменационный код:', token);
    }
}

function exitQuiz() {
    if (typeof DuelManager !== 'undefined' && DuelManager.active) {
        DuelManager.surrenderDuel();
        return;
    }
    if (isPuzzleMode) {
        if (confirm('Выйти из режима сборки пазла? Прогресс текущей сессии будет сброшен.')) {
            exitPuzzleMode();
        }
        return;
    }
    if (isExamMode) {
        if (confirm('Внимание! Вы находитесь в режиме контрольной работы. При выходе попытка завершится досрочно, а набранные баллы будут зафиксированы. Завершить?')) {
            finishExamEarly(false);
        }
        return;
    }
    if (confirm('Завершить викторину?')) {
        showResults();
    }
}

function exitQuizDirectly() {
    if (isPuzzleMode) {
        exitPuzzleMode();
        return;
    }
    stopTimer();
    stopGlobalExamTimer();
    disableAntiCheat();
    isExamMode = false;
    setBasemapVisible(true);
    const map = getMapObject();
    if (map && map.getPane('markerPane')) {
        map.getPane('markerPane').style.pointerEvents = '';
    }
    if (map && window._clickBlocker) {
        try {
            if (window._clickHandler) {
                window._clickBlocker.off('click', window._clickHandler);
            }
            map.removeLayer(window._clickBlocker);
        } catch(e) {}
        window._clickBlocker = null;
        window._clickHandler = null;
    }
    clearMarkers();
    enablePopups();
    resetActiveHighlight(false);
    restoreAllLayers();
    resetMapView();

    currentQuiz = null;
    resetQuiz();
    _isAdaptiveQuiz = false;
    setTimeout(setupDistrictClickListeners, 300);

    document.getElementById('quiz-mode').style.display = 'none';
    document.getElementById('results-mode').style.display = 'none';
    document.getElementById('study-mode').style.display = 'none';
    document.getElementById('normal-mode').style.display = 'block';
}

function showResults() {
    clearMarkers();
    setBasemapVisible(true);
    resetActiveHighlight(true);
    resetMapView();
    restoreAllLayers();
    enablePopups();
    stopTimer();
    stopGlobalExamTimer();
    disableAntiCheat();
    document.body.classList.remove('exam-mode');
    removeExamKioskTopBar();

    const wasExam = isExamMode;
    const finalExamViolations = examCheatingViolations;
    let finalExamStatus = examStatus;
    if (wasExam && finalExamViolations >= 2) {
        finalExamStatus = 'cheating_detected';
    }

    setTimeout(setupDistrictClickListeners, 500);

    document.getElementById('quiz-mode').style.display = 'none';
    document.getElementById('normal-mode').style.display = 'none';
    document.getElementById('study-mode').style.display = 'none';
    document.getElementById('results-mode').style.display = 'block';

    // Гарантируем корректный расчет максимального балла при досрочном выходе
    if (!maxPossibleScore || maxPossibleScore <= 0) {
        if (quizData && quizData.length > 0) {
            maxPossibleScore = quizData.reduce((acc, q) => acc + (q.type === 'center' ? 3 : 1), 0);
        } else {
            maxPossibleScore = totalQuestions || 10;
        }
    }

    const accuracy = maxPossibleScore > 0 ? Math.round((score / maxPossibleScore) * 100) : 0;
    const studentInfo = getCurrentStudentInfo();

    const rc = document.getElementById('results-content');
    if (!rc) return;

    if (wasExam) {
        examToken = generateExamToken(studentInfo, score, maxPossibleScore, finalExamStatus, finalExamViolations);

        let statusBadge = '';
        let statusTitle = '';
        if (finalExamStatus === 'cheating_detected') {
            statusBadge = `<div style="background: #FEE2E2; border: 1px solid #FCA5A5; color: #991B1B; padding: 10px 14px; border-radius: 10px; font-weight: 700; font-size: 13px; margin: 10px 0;">
                ⚠️ Подозрение на списывание (${finalExamViolations} перекл. вкладок)
            </div>`;
            statusTitle = 'Контрольная работа аннулирована';
        } else if (finalExamStatus === 'timeout') {
            statusBadge = `<div style="background: #FEF3C7; border: 1px solid #FCD34D; color: #92400E; padding: 10px 14px; border-radius: 10px; font-weight: 700; font-size: 13px; margin: 10px 0;">
                ⏳ Время истекло
            </div>`;
            statusTitle = 'Контрольная работа завершена по таймеру';
        } else if (finalExamStatus === 'early_finish') {
            statusBadge = `<div style="background: #FEF3C7; border: 1px solid #FCD34D; color: #92400E; padding: 10px 14px; border-radius: 10px; font-weight: 700; font-size: 13px; margin: 10px 0;">
                ⚠️ Завершено досрочно
            </div>`;
            statusTitle = 'Контрольная работа завершена досрочно';
        } else if (finalExamViolations > 0) {
            statusBadge = `<div style="background: #FEF3C7; border: 1px solid #FCD34D; color: #92400E; padding: 10px 14px; border-radius: 10px; font-weight: 700; font-size: 13px; margin: 10px 0;">
                ⚠️ Сдано с замечанием (${finalExamViolations} переключение)
            </div>`;
            statusTitle = 'Контрольная работа сдана с замечанием';
        } else {
            statusBadge = `<div style="background: #DCFCE7; border: 1px solid #86EFAC; color: #166534; padding: 10px 14px; border-radius: 10px; font-weight: 700; font-size: 13px; margin: 10px 0;">
                ✓ Экзамен успешно сдан без нарушений
            </div>`;
            statusTitle = 'Контрольная работа успешно сдана!';
        }

        const studentLine = studentInfo 
            ? `<div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px; padding: 8px 12px; margin: 8px 0; text-align: left; font-size: 12px;">
                 <div><b>Студент:</b> ${escapeHtml(studentInfo.name)}</div>
                 <div style="color: #64748B;"><b>Группа:</b> ${escapeHtml(studentInfo.group)} | <b>Email:</b> ${escapeHtml(studentInfo.email)}</div>
               </div>`
            : `<div style="color: #D97706; font-size: 12px; margin: 6px 0;">⚠️ Авторизуйтесь через главное меню для привязки к группе ЮФУ.</div>`;

        rc.innerHTML = `
            <div style="text-align: center;">
                <div style="font-size: 38px; margin: 4px 0;">📝</div>
                <h3 style="margin: 4px 0 6px 0; color: #0F172A; font-size: 16px;">${statusTitle}</h3>
                ${statusBadge}
                ${studentLine}
                <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 12px; margin: 10px 0; box-shadow: 0 2px 8px rgba(0,0,0,0.04);">
                    <div style="font-size: 22px; font-weight: 800; color: #1E293B;">${score} из ${maxPossibleScore} баллов</div>
                    <div style="font-size: 13px; font-weight: 700; color: ${accuracy >= 65 ? '#10B981' : accuracy >= 40 ? '#F59E0B' : '#EF4444'}; margin-top: 2px;">
                        Результативность: ${accuracy}%
                    </div>
                </div>

                <div class="exam-token-card">
                    <div style="font-size: 11px; font-weight: 700; color: #64748B; text-transform: uppercase; letter-spacing: 0.5px;">
                        Цифровой токен ведомости (ЮФУ)
                    </div>
                    <div class="exam-token-val" id="exam-token-display">${escapeHtml(examToken)}</div>
                    <div>
                        <button onclick="copyExamToken('${escapeHtml(examToken)}')" class="token-copy-btn">📋 Скопировать код</button>
                    </div>
                    <div style="font-size: 11px; color: #94A3B8; margin-top: 6px;">
                        Аттестационная оценка для этого режима недоступна
                    </div>
                </div>
            </div>
        `;
        examToken = '';
        rc.innerHTML = `<div style="text-align:center"><h3>Синхронная тренировка завершена</h3><p>Результат рассчитан в браузере и не является аттестационной оценкой.</p><p>${score} из ${maxPossibleScore} баллов (${accuracy}%)</p></div>`;
    } else {
        let message = '', emoji = '';
        if (accuracy >= 85) { message = 'Превосходно!'; emoji = '🏆'; }
        else if (accuracy >= 65) { message = 'Хорошо!'; emoji = '👍'; }
        else if (accuracy >= 45) { message = 'Удовлетворительно.'; emoji = '📚'; }
        else { message = 'Попробуйте ещё раз!'; emoji = '💪'; }

        const studentLine = studentInfo ? `<p style="margin: 4px 0; font-size: 13px; color: #0284C7;">Студент: <strong>${escapeHtml(studentInfo.name)}</strong>${studentInfo.group ? ` (${escapeHtml(studentInfo.group)})` : ''}</p>` : '';
        const mistakes = Array.isArray(currentSessionMistakesDetails) ? currentSessionMistakesDetails : [];
        const uniqueMistakes = [];
        const seenMistakes = new Set();
        mistakes.forEach((m) => {
            const key = m.targetName || m.correctAnswer || m.districtName;
            if (!key || seenMistakes.has(key)) return;
            seenMistakes.add(key);
            uniqueMistakes.push(m);
        });
        const mistakesHtml = uniqueMistakes.length
            ? `<div style="margin-top:12px;text-align:left;background:rgba(239,68,68,0.06);border:1px solid rgba(239,68,68,0.22);border-radius:10px;padding:10px;">
                    <div style="font-size:12px;font-weight:700;color:#DC2626;margin-bottom:6px;">Объекты для повторения (${uniqueMistakes.length}):</div>
                    <ul style="margin:0;padding-left:16px;font-size:11.5px;color:#334155;max-height:140px;overflow-y:auto;">
                        ${uniqueMistakes.slice(0, 8).map((m) => `<li><strong>${escapeHtml(m.targetName || m.correctAnswer)}</strong>${m.studentAnswer ? ` — ответ: ${escapeHtml(m.studentAnswer)}` : ''}</li>`).join('')}
                    </ul>
                    <button type="button" onclick="openWeaknessHeatmapModal()" style="margin-top:8px;width:100%;padding:7px 10px;border-radius:8px;border:1px solid #F59E0B;background:#FFFBEB;color:#B45309;font-size:12px;font-weight:700;cursor:pointer;">🔥 Открыть слабые места и повторить</button>
               </div>`
            : '';

        rc.innerHTML = `
            <div style="font-size: 42px; margin: 10px 0;">${emoji}</div>
            ${studentLine}
            <h3 style="margin: 6px 0; color: #1E293B;">${score} из ${maxPossibleScore} баллов</h3>
            <p style="margin: 4px 0; font-size: 13px; color: #475569;">Результативность: <strong>${accuracy}%</strong></p>
            <p style="margin-top: 6px; font-size: 12px; color: #64748B;">${message}</p>
            ${mistakesHtml}
        `;
    }

    saveResult(accuracy, wasExam, examToken, finalExamViolations, finalExamStatus);
    isExamMode = false;
    currentQuiz = null;
    _isAdaptiveQuiz = false;
}

function closeResultsAndReturnToMenu() {
    document.body.classList.remove('exam-mode');
    removeExamKioskTopBar();
    document.getElementById('results-mode').style.display = 'none';
    document.getElementById('normal-mode').style.display = 'block';
    resetQuiz();
}

function saveResult(accuracy, wasExam = false, token = '', violations = 0, examStatusText = 'passed') {
    const student = getCurrentStudentInfo();
    let timeSec = Math.round((Date.now() - (quizStartTime || Date.now())) / 1000);
    let timeStr = `${Math.floor(timeSec / 60)} мин. ${timeSec % 60} сек.`;

    let displayStatus = wasExam ? 'Непроверенная тренировка' : 'Пройдено';
    if (wasExam) {
        if (examStatusText === 'cheating_detected' || violations >= 2) {
            displayStatus = 'Подозрение на списывание';
        } else if (examStatusText === 'timeout') {
            displayStatus = 'Время истекло';
        } else if (examStatusText === 'early_finish') {
            displayStatus = 'Завершено досрочно';
        } else if (violations > 0) {
            displayStatus = 'С замечанием';
        } else {
            displayStatus = 'Сдано';
        }
    }

    if (wasExam) displayStatus = 'Непроверенная тренировка';
    const hasZeroMistakes = (!currentSessionMistakes || currentSessionMistakes.length === 0) && (maxPossibleScore || 0) > 0;
    if (accuracy === 100 || hasZeroMistakes) {
        unlockAchievement('cartographer');
    }

    const storageKey = getResultsStorageKey();
    const results = JSON.parse(localStorage.getItem(storageKey) || '[]');
    const submissionId = 'sub_' + Date.now() + '_' + Math.random().toString(36).slice(2, 10);
    const clientTimestamp = Date.now();

    results.push({
        date: new Date().toLocaleString(),
        student: student ? student.name : 'Анонимно',
        group: student ? student.group : '-',
        type: wasExam ? `Тренировка (${examCategory})` : currentQuiz,
        score: score,
        maxScore: maxPossibleScore,
        accuracy: accuracy,
        time_spent: timeStr,
        is_exam: false,
        is_adaptive: !!_isAdaptiveQuiz,
        exam_token: token,
        violations: violations,
        exam_status: displayStatus,
        session_id: '',
        mistakes_log: currentSessionMistakes || [],
        submission_id: submissionId,
        client_timestamp: clientTimestamp
    });
    localStorage.setItem(storageKey, JSON.stringify(results));

    if (currentSyncSessionId) {
        try {
            localStorage.setItem('sfedu_exam_submitted_' + (getCurrentStudentInfo()?.id || 'guest') + '_' + currentSyncSessionId, 'true');
        } catch(e) {}
    }

    const submitPayload = {
        email: student ? student.email : 'student@sfedu.ru',
        name: student ? student.name : (currentSyncGroupName ? `Студент (${currentSyncGroupName})` : 'Анонимный студент'),
        group: student ? student.group : (currentSyncGroupName || '-'),
        quiz_type: wasExam ? `Тренировка: ${examCategory}` : (currentQuiz || 'quiz'),
        region: window.currentRegionKey || null,
        mode: currentQuiz || 'quiz',
        score: score,
        max_score: maxPossibleScore,
        accuracy: accuracy,
        time_spent: timeStr,
        is_exam: false,
        is_adaptive: !!_isAdaptiveQuiz,
        exam_token: token,
        violations: violations,
        exam_status: displayStatus,
        session_id: '',
        mistakes_log: currentSessionMistakes || [],
        teacher_id: currentSyncTeacherId || (student && student.teacher_id) || 'teacher-geo-01',
        submission_id: submissionId,
        client_timestamp: clientTimestamp
    };

    // Сохраняем в офлайн-очередь гарантированной доставки
    if (typeof enqueuePendingResult === 'function') {
        enqueuePendingResult(submitPayload);
    }
    if (typeof clearActiveQuizDraft === 'function') {
        clearActiveQuizDraft();
    }

    // Проверяем сетевой статус
    if (typeof navigator !== 'undefined' && !navigator.onLine) {
        if (typeof showNetworkNotificationToast === 'function') {
            showNetworkNotificationToast('offline', '⚠️ Нет сети: результаты сохранены локально и будут отправлены при подключении');
        }
    } else {
        fetch('/api/results/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(submitPayload)
        }).then(res => {
            if (res.ok) {
                if (typeof dequeuePendingResult === 'function') {
                    dequeuePendingResult(submissionId);
                }
            } else {
                if (typeof showNetworkNotificationToast === 'function') {
                    showNetworkNotificationToast('warning', '⚠️ Сервер временно недоступен: результат сохранен локально');
                }
            }
        }).catch(e => {
            if (typeof showNetworkNotificationToast === 'function') {
                showNetworkNotificationToast('offline', '⚠️ Ошибка связи: результат сохранен в очереди и синхронизируется автоматически');
            }
        });
    }

    // Проверка условий достижений
    // Speedrunner: сдача быстрее половины лимита времени при точности > 80%
    const totalAllowedTime = wasExam ? ((window.currentSyncTimeLimit || 10) * 60) : (totalQuestions * 20);
    if (totalAllowedTime > 0 && timeSec <= (totalAllowedTime / 2) && accuracy > 80) {
        unlockAchievement('speedrunner');
    }

    // Hydrologist: 100% точность в викторине по рекам
    const isRiverQuiz = (currentQuiz === 'river' || (examCategory && examCategory.toLowerCase().includes('рек')) || (currentQuiz && currentQuiz.toLowerCase().includes('рек')));
    if (isRiverQuiz && accuracy === 100) {
        unlockAchievement('hydrologist');
    }

    // Geo-erudite: максимальный балл в комплексном экзамене
    const isMixedExam = wasExam && (examCategory === 'mixed' || String(examCategory).toLowerCase().includes('комплекс'));
    if (isMixedExam && accuracy === 100) {
        unlockAchievement('geo_erudite');
    }

    // Steel nerves: 100% точность без нарушений Anti-Cheat
    if (wasExam && accuracy === 100 && violations === 0) {
        unlockAchievement('steel_nerves');
    }
}

let globalLeaderboardCache = [];
let currentLbTab = 'global';
let currentLbFilter = 'all';

function showLeaderboard() {
    fetch('/api/results/leaderboard')
    .then(res => res.json())
    .then(data => {
        globalLeaderboardCache = data;
        renderLeaderboardModal();
    }).catch(e => alert('Не удалось загрузить таблицу лидеров с сервера'));
}

function switchLbTab(tab) {
    currentLbTab = tab;
    updateLbView();
}

function switchLbFilter(filter) {
    currentLbFilter = filter;
    updateLbView();
}

function renderLeaderboardModal() {
    let existing = document.getElementById('leaderboard-modal-container');
    if (existing) existing.remove();

    let html = `
    <div class="welcome-overlay" id="leaderboard-modal-container">
        <div class="welcome-card leaderboard-modal-card" style="text-align: center; max-width: 700px;">
            <h3>🏆 Центр успеваемости и лидеров</h3>
            
            <div class="lb-main-tabs">
                <button onclick="switchLbTab('global')" id="lb-tab-global" class="lb-tab-btn ${currentLbTab==='global'?'active':''}">🌍 Глобальный топ</button>
                <button onclick="switchLbTab('profile')" id="lb-tab-profile" class="lb-tab-btn ${currentLbTab==='profile'?'active':''}">👤 Мой профиль и история</button>
            </div>

            <div id="lb-content-area" class="lb-content-fade">
                ${getLbContentHtml()}
            </div>

            <button type="button" onclick="closeLeaderboardModal()" class="btn btn-primary" style="margin-top: 18px; padding: 10px 32px; background: linear-gradient(135deg, var(--primary, #2563EB), var(--primary-dark, #1D4ED8)); color: #FFFFFF !important; font-size: 13.5px; font-weight: 700; border-radius: 10px; border: none; cursor: pointer; box-shadow: 0 4px 14px rgba(37,99,235,0.35); transition: all 0.2s ease;" onmouseover="this.style.transform='translateY(-1.5px)'; this.style.boxShadow='0 6px 18px rgba(37,99,235,0.45)';" onmouseout="this.style.transform='none'; this.style.boxShadow='0 4px 14px rgba(37,99,235,0.35)';">Закрыть</button>
        </div>
    </div>
    `;
    document.body.insertAdjacentHTML('beforeend', html);
}

function updateLbView() {
    let area = document.getElementById('lb-content-area');
    if (!area) return;

    let btnGlobal = document.getElementById('lb-tab-global');
    let btnProfile = document.getElementById('lb-tab-profile');
    if (btnGlobal && btnProfile) {
        if (currentLbTab === 'global') {
            btnGlobal.classList.add('active');
            btnProfile.classList.remove('active');
        } else {
            btnProfile.classList.add('active');
            btnGlobal.classList.remove('active');
        }
    }

    area.classList.add('fade-anim');
    setTimeout(() => {
        area.innerHTML = getLbContentHtml();
        area.classList.remove('fade-anim');
    }, 150);
}

function getLbContentHtml() {
    let filtersHtml = `
    <div class="lb-filters">
        <button onclick="switchLbFilter('all')" class="lb-filter-chip ${currentLbFilter==='all'?'active':''}">Все тесты</button>
        <button onclick="switchLbFilter('district')" class="lb-filter-chip ${currentLbFilter==='district'?'active':''}">Территории</button>
        <button onclick="switchLbFilter('neighbor')" class="lb-filter-chip ${currentLbFilter==='neighbor'?'active':''}">Соседи</button>
        <button onclick="switchLbFilter('river')" class="lb-filter-chip ${currentLbFilter==='river'?'active':''}">Реки</button>
        <button onclick="switchLbFilter('center')" class="lb-filter-chip ${currentLbFilter==='center'?'active':''}">Центры</button>
    </div>`;

    if (currentLbTab === 'global') {
        let data = globalLeaderboardCache;
        if (currentLbFilter !== 'all') {
            data = data.filter(r => r.quiz_type === currentLbFilter);
        }

        if (!data || data.length === 0) {
            return filtersHtml + '<p style="color: #64748B; font-size: 13px; margin: 25px 0;">Пока нет результатов в этой категории.</p>';
        }

        let tableHtml = filtersHtml + '<div class="lb-table-wrap"><table class="lb-styled-table"><tr><th>№</th><th>Участник</th><th>Тест</th><th>Баллы</th><th>%</th></tr>';
        data.forEach((r, index) => {
            tableHtml += `<tr><td>${escapeHtml(r.rank)}</td><td>${escapeHtml(r.name)}</td><td>${escapeHtml(r.quiz_type)}</td><td><b>${escapeHtml(r.score)}/${escapeHtml(r.max_score)}</b></td><td>${escapeHtml(r.accuracy)}%</td></tr>`;
        });
        tableHtml += '</table></div>';
        return tableHtml;
    } else {
        let student = getCurrentStudentInfo();
        if (!student) {
            return `
            <div style="padding: 30px 10px; text-align: center;">
                <p style="color: #64748B; font-size: 13.5px; margin-bottom: 15px;">Чтобы просматривать личную статистику и историю, авторизуйтесь через корпоративную почту.</p>
                <button onclick="goToMainAuth()" class="btn-start">Войти через Главное меню</button>
            </div>`;
        }

        let allResults = JSON.parse(localStorage.getItem(getResultsStorageKey()) || '[]');
        let myResults = allResults.filter(r => student && r.student === student.name);

        if (currentLbFilter !== 'all') {
            myResults = myResults.filter(r => r.type === currentLbFilter);
        }

        if (myResults.length === 0) {
            return filtersHtml + `
            <div style="padding: 25px 10px; text-align: center;">
                <p style="font-weight: 700; color: #0369A1; font-size: 14px;">Привет, ${escapeHtml(student.name)} (${escapeHtml(student.group)})!</p>
                <p style="color: #64748B; font-size: 13px; margin-top: 8px;">У вас пока нет сохраненных результатов в выбранной категории.</p>
            </div>`;
        }

        let bestResult = [...myResults].sort((a,b) => b.accuracy - a.accuracy || b.score - a.score)[0];
        let lastResults = [...myResults].reverse();

        let profileHtml = filtersHtml + `
        <div style="text-align: left; margin-bottom: 12px; background: #F0FDF4; border: 1px solid #BBF7D0; padding: 10px 14px; border-radius: 12px;">
            <p style="margin: 0; font-size: 12.5px; color: #166534; font-weight: 700;">👤 Студент: ${escapeHtml(student.name)}</p>
            <p style="margin: 2px 0 0 0; font-size: 11.5px; color: #15803D;">Группа: ${escapeHtml(student.group)}</p>
        </div>

        <div style="margin-bottom: 12px; text-align: left;">
            <h4 style="margin: 0 0 5px 0; font-size: 12.5px; color: #1E293B;">⭐ Лучший результат:</h4>
            <div style="background: #FFFBEB; border: 1px solid #FDE68A; padding: 8px 12px; border-radius: 9px; font-size: 11.5px; color: #92400E; display: flex; justify-content: space-between; align-items: center;">
                <span>Тест: <b>${escapeHtml(bestResult.type)}</b> | Баллы: <b>${escapeHtml(bestResult.score)}/${escapeHtml(bestResult.maxScore)}</b> (${escapeHtml(bestResult.accuracy)}%)</span>
                <span>⏱ ${escapeHtml(bestResult.time_spent)}</span>
            </div>
        </div>

        <div style="text-align: left;">
            <h4 style="margin: 0 0 5px 0; font-size: 12.5px; color: #1E293B;">📜 История прохождений:</h4>
            <div class="lb-table-wrap">
                <table class="lb-styled-table">
                    <tr><th>Дата</th><th>Тест</th><th>Баллы</th><th>%</th><th>Время</th></tr>`;
        
        lastResults.forEach(r => {
            profileHtml += `<tr><td>${escapeHtml(r.date)}</td><td>${escapeHtml(r.type)}</td><td><b>${escapeHtml(r.score)}/${escapeHtml(r.maxScore)}</b></td><td>${escapeHtml(r.accuracy)}%</td><td>${escapeHtml(r.time_spent)}</td></tr>`;
        });

        profileHtml += `</table></div></div>`;
        return profileHtml;
    }
}

function closeLeaderboardModal() {
    let el = document.getElementById('leaderboard-modal-container');
    if (el) el.remove();
}

function resetQuiz() {
    stopTimer();
    currentSessionMistakes = [];
    currentSessionMistakesDetails = [];
    currentQuestion = 0;
    score = 0;
    maxPossibleScore = 0;
    quizData = [];
    selectedOption = null;
    updateScore();
    clearMarkers();
    _isAdaptiveQuiz = false;
    _adaptivePools = null;
}

function shuffleArray(array) {
    for (let i = array.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [array[i], array[j]] = [array[j], array[i]];
    }
}

function closeWelcomeModal() {
    const modal = document.getElementById('welcome-modal');
    if (modal) {
        modal.classList.add('fade-out');
        setTimeout(() => {
            modal.style.display = 'none';
        }, 250);
    }
    const dontShow = document.getElementById('dont-show-welcome');
    if (dontShow && dontShow.checked) {
        localStorage.setItem('rostovMapHideWelcome', 'true');
    }
}

function openWelcomeModal() {
    const modal = document.getElementById('welcome-modal');
    if (modal) {
        modal.classList.remove('fade-out');
        modal.style.display = 'flex';
    }
}

function goToMainAuth() {
    const nextUrl = encodeURIComponent(window.location.pathname + window.location.search);
    window.location.href = `/login?next=${nextUrl}`;
}

async function logoutStudent() {
    try {
        await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' });
    } catch (e) {}
    localStorage.removeItem('sfeduStudent');
    localStorage.removeItem('activeExamSession');
    localStorage.removeItem('rostovQuizResults');
    localStorage.removeItem('geoatlas_achievements');
    if ('caches' in window) {
        const keys = await caches.keys();
        await Promise.all(keys.filter(key => key.startsWith('geoatlas-')).map(key => caches.delete(key)));
    }
    navigator.serviceWorker?.controller?.postMessage({ type: 'GEOATLAS_LOGOUT' });
    updateStudentHeader();
    window.location.href = '/';
}

async function syncQuizAuthSession() {
    try {
        const res = await fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            if (data && data.user) {
                localStorage.setItem('sfeduStudent', JSON.stringify(data.user));
                updateStudentHeader();
                return data.user;
            }
        }
        localStorage.removeItem('sfeduStudent');
        updateStudentHeader();
    } catch (e) {}
    return getCurrentStudentInfo();
}

function getCurrentStudentInfo() {
    try {
        const raw = localStorage.getItem('sfeduStudent');
        return raw ? JSON.parse(raw) : null;
    } catch(e) {
        return null;
    }
}

function updateStudentHeader() {
    const student = getCurrentStudentInfo();
    const authBtn = document.getElementById('auth-top-btn');
    const profileBox = document.getElementById('student-profile-badge');
    const isDesktop = window.innerWidth >= 1024;

    if (student) {
        if (authBtn) {
            authBtn.classList.add('hidden');
            authBtn.style.removeProperty('display');
        }
        if (profileBox) {
            profileBox.classList.remove('hidden');
            if (isDesktop) {
                profileBox.style.setProperty('display', 'flex', 'important');
            } else {
                profileBox.style.removeProperty('display');
            }
            profileBox.style.cursor = 'pointer';
            profileBox.onclick = openStudentProfileModal;
            const nameEl = document.getElementById('student-badge-name');
            const groupEl = document.getElementById('student-badge-group');
            if (nameEl) nameEl.textContent = student.name || student.email || 'Студент';
            if (groupEl) {
                const metaParts = [student.group, student.badge].filter(Boolean);
                groupEl.textContent = metaParts.join(' · ');
            }
        }
    } else {
        if (authBtn) {
            authBtn.classList.remove('hidden');
            if (isDesktop) {
                authBtn.style.setProperty('display', 'inline-flex', 'important');
            } else {
                authBtn.style.removeProperty('display');
            }
        }
        if (profileBox) {
            profileBox.classList.add('hidden');
            profileBox.style.removeProperty('display');
        }
    }

    const adminButtons = Array.from(document.querySelectorAll('.admin-btn, .mobile-nav-item[onclick*="/admin"], .mobile-nav-item[data-role-admin]'));
    const role = student && student.role ? String(student.role) : '';
    const isStaff = ['admin', 'teacher', 'dean'].includes(role);
    const cabinetHref = role === 'teacher' ? '/education' : '/admin';
    adminButtons.forEach((btn) => {
        if (!isStaff) {
            btn.style.setProperty('display', 'none', 'important');
            btn.hidden = true;
        } else {
            btn.hidden = false;
            btn.style.removeProperty('display');
            if (btn.classList.contains('mobile-nav-item')) {
                btn.onclick = () => { window.location.href = cabinetHref; };
                const text = role === 'teacher' ? 'Кабинет преподавателя' : 'Панель администратора';
                btn.innerHTML = `<span class="nav-icon">👨‍🏫</span> ${text}`;
            } else {
                btn.onclick = () => window.open(cabinetHref, '_blank');
                btn.title = role === 'teacher' ? 'Кабинет преподавателя (/education)' : 'Панель администратора (/admin)';
            }
        }
    });

    // Синхронизируем мобильное меню
    const mobileProfile = document.getElementById('mobile-nav-profile-container');
    const mobileAuth = document.getElementById('mobile-nav-auth-btn');
    if (mobileProfile && mobileAuth) {
        if (student) {
            mobileProfile.style.display = 'flex';
            mobileAuth.style.display = 'none';
            const mn = document.getElementById('mobile-nav-name');
            const mg = document.getElementById('mobile-nav-group');
            if (mn) mn.textContent = student.name || 'Студент';
            if (mg) mg.textContent = student.group || 'Группа';
        } else {
            mobileProfile.style.display = 'none';
            mobileAuth.style.display = 'flex';
        }
    }
}
window.updateStudentHeader = updateStudentHeader;

function ensureQuizMapTitleAndEsc() {
    if (typeof document === 'undefined') return;
    if (!document.title || document.title.includes('.html') || document.title.includes('127.0.0.1')) {
        const reg = (window.currentRegionKey || (location.pathname.includes('krasnodar') ? 'krasnodar' : location.pathname.includes('rostov') ? 'rostov' : ''));
        const mapNames = { rostov: 'Ростовская область', krasnodar: 'Краснодарский край' };
        document.title = mapNames[reg] ? `${mapNames[reg]} — Учебный атлас | GeoAtlas` : 'Региональный атлас | GeoAtlas';
    }
    if (!document._gaQuizEscBound) {
        document._gaQuizEscBound = true;
        document.addEventListener('keydown', (e) => {
            if (e.key !== 'Escape') return;
            const wm = document.getElementById('welcome-modal');
            if (wm && wm.style.display !== 'none' && typeof closeWelcomeModal === 'function') closeWelcomeModal();
            const am = document.getElementById('adaptive-modal');
            if (am && am.style.display !== 'none' && typeof closeAdaptiveModal === 'function') closeAdaptiveModal();
            const pm = document.getElementById('student-dashboard-modal') || document.getElementById('student-achievements-modal');
            if (pm && pm.style.display !== 'none' && typeof closeStudentProfileModal === 'function') closeStudentProfileModal();
            const hm = document.getElementById('weakness-heatmap-modal');
            if (hm) hm.remove();
            const lbm = document.getElementById('quiz-leaderboard-modal');
            if (lbm && lbm.style.display !== 'none') lbm.style.display = 'none';
        });
    }
}

if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
        if (typeof document.addEventListener === 'function') {
            document.addEventListener('DOMContentLoaded', () => {
                updateStudentHeader();
                ensureQuizMapTitleAndEsc();
                syncQuizAuthSession();
            });
        }
    } else {
        updateStudentHeader();
        ensureQuizMapTitleAndEsc();
        syncQuizAuthSession();
    }
}
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('load', updateStudentHeader);
}

function injectExamProctorStyles() {
    if (document.getElementById('exam-proctor-injected-styles')) return;
    const style = document.createElement('style');
    style.id = 'exam-proctor-injected-styles';
    style.textContent = `
        @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;700;800&display=swap');

        .timer-track {
            width: 100% !important;
            height: 6px !important;
            background: rgba(255, 255, 255, 0.12) !important;
            border-radius: 999px !important;
            overflow: hidden !important;
        }

        #timer-bar {
            width: 100% !important;
            height: 100% !important;
            border-radius: 999px !important;
            background: linear-gradient(90deg, #8B5CF6, #38BDF8) !important;
            box-shadow: 0 0 8px rgba(56, 189, 248, 0.4) !important;
            transition: width 1s linear, background 0.3s !important;
        }

        .welcome-feature {
            cursor: pointer !important;
            transition: transform 0.2s, box-shadow 0.2s !important;
        }
        .welcome-feature:hover {
            transform: translateY(-2px) !important;
            box-shadow: 0 6px 16px rgba(0,0,0,0.08) !important;
        }

        .btn-confirm, #confirm-button {
            display: flex !important;
            align-items: center !important;
            justify-content: center !important;
            width: 100% !important;
            padding: 12px 16px !important;
            border-radius: 8px !important;
            font-size: 13.5px !important;
            font-weight: 700 !important;
            line-height: 1.4 !important;
            letter-spacing: -0.1px !important;
            background: linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%) !important;
            color: #FFFFFF !important;
            border: 1px solid rgba(255, 255, 255, 0.15) !important;
            box-shadow: 0 4px 14px rgba(37, 99, 235, 0.3) !important;
            box-sizing: border-box !important;
            margin-top: 10px !important;
            cursor: pointer !important;
            transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1) !important;
            text-align: center !important;
            white-space: normal !important;
            min-height: 44px !important;
        }

        .btn-confirm:hover, #confirm-button:hover {
            transform: translateY(-1.5px) !important;
            box-shadow: 0 6px 20px rgba(37, 99, 235, 0.42) !important;
            filter: brightness(1.05) !important;
        }

        .btn-confirm:active, #confirm-button:active {
            transform: translateY(0.5px) scale(0.985) !important;
        }

        .btn-group-vertical > .btn,
        .btn-group-vertical > button {
            width: 100% !important;
            margin: 0 !important;
            padding: 12px 16px !important;
            border-radius: 8px !important;
            font-size: 13px !important;
            font-weight: 600 !important;
            justify-content: center !important;
            text-align: center !important;
            min-height: 44px !important;
            box-sizing: border-box !important;
        }

        body.exam-mode #top-nav-panel,
        body.exam-mode .top-nav-buttons,
        body.exam-mode #auth-top-btn,
        body.exam-mode #student-profile-badge,
        body.exam-mode .leaderboard-top-btn,
        body.exam-mode .help-circle-btn,
        body.exam-mode .admin-btn,
        body.exam-mode .reset-map-btn {
            display: none !important;
            visibility: hidden !important;
            pointer-events: none !important;
        }

        body.exam-mode #quiz-controls,
        body.exam-mode .app-card {
            top: 20px !important;
            max-height: calc(100vh - 40px) !important;
        }

        body.exam-mode .leaflet-top {
            top: 20px !important;
        }

        .exam-sidebar-bar {
            background: linear-gradient(135deg, #1E1B4B 0%, #312E81 100%) !important;
            border: 1px solid #6366F1 !important;
            border-radius: 10px !important;
            padding: 10px 12px !important;
            margin-bottom: 12px !important;
            color: #FFFFFF !important;
            box-shadow: 0 4px 14px rgba(30, 27, 75, 0.25) !important;
        }

        .exam-sidebar-top {
            display: flex !important;
            align-items: center !important;
            justify-content: space-between !important;
            gap: 8px !important;
            margin-bottom: 6px !important;
        }

        .exam-sidebar-status {
            display: flex !important;
            align-items: center !important;
            gap: 6px !important;
        }

        .exam-sidebar-dot {
            width: 8px !important;
            height: 8px !important;
            border-radius: 50% !important;
            background: #EF4444 !important;
            box-shadow: 0 0 8px #EF4444 !important;
            animation: syncPulse 1.5s infinite !important;
        }

        .exam-sidebar-title {
            font-size: 11px !important;
            font-weight: 800 !important;
            letter-spacing: 0.5px !important;
            color: #E0E7FF !important;
            text-transform: uppercase !important;
        }

        .exam-sidebar-timer-box {
            background: rgba(15, 23, 42, 0.85) !important;
            padding: 4px 10px !important;
            border-radius: 6px !important;
            border: 1px solid rgba(255, 255, 255, 0.15) !important;
            display: flex !important;
            align-items: center !important;
            gap: 5px !important;
        }

        .exam-sidebar-timer-text {
            font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace !important;
            font-size: 14.5px !important;
            font-weight: 800 !important;
            color: #FBBF24 !important;
            letter-spacing: 0.5px !important;
        }

        .exam-sidebar-meta {
            font-size: 11px !important;
            color: #CBD5E1 !important;
            display: flex !important;
            justify-content: space-between !important;
            align-items: center !important;
            border-top: 1px solid rgba(255, 255, 255, 0.12) !important;
            padding-top: 6px !important;
            gap: 8px !important;
        }

        .exam-sidebar-meta b {
            color: #FFFFFF !important;
        }
    `;
    document.head.appendChild(style);
}

function hideMapLoader(immediate = false) {
    const loader = document.getElementById('map-loader');
    if (!loader) return;
    loader.classList.add('hidden');
    loader.style.pointerEvents = 'none';
    if (immediate) {
        loader.style.display = 'none';
        return;
    }
    setTimeout(() => {
        if (loader && loader.classList.contains('hidden')) {
            loader.style.display = 'none';
        }
    }, 450);
}

function setupQuizHotkeys() {
    window.addEventListener('keydown', function(e) {
        // Проверяем фокус: не перехватываем ввод в формах и полях
        const activeEl = document.activeElement;
        const tag = activeEl ? activeEl.tagName.toLowerCase() : '';
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || (activeEl && activeEl.isContentEditable)) {
            return;
        }

        // Проверяем модальные окна
        const visibleModals = document.querySelectorAll('.welcome-overlay, .modal-backdrop, #main-auth-modal, #leaderboard-modal-container');
        for (const modal of visibleModals) {
            if (modal.style.display && modal.style.display !== 'none' && window.getComputedStyle(modal).display !== 'none') {
                return;
            }
        }

        // Горячие клавиши активны ТОЛЬКО когда открыт вопрос теста
        const quizMode = document.getElementById('quiz-mode');
        if (!quizMode || quizMode.style.display === 'none' || window.getComputedStyle(quizMode).display === 'none') {
            return;
        }

        // Клавиши 1, 2, 3, 4 выбирают вариант
        if (['1', '2', '3', '4'].includes(e.key)) {
            const index = parseInt(e.key, 10) - 1;
            const options = document.querySelectorAll('.quiz-option');
            if (options && options[index] && !options[index].disabled) {
                e.preventDefault();
                options[index].click();
            }
            return;
        }

        // Клавиша Enter подтверждает ответ
        if (e.key === 'Enter') {
            const confirmBtn = document.getElementById('confirm-button');
            if (confirmBtn && !confirmBtn.disabled && confirmBtn.offsetParent !== null) {
                e.preventDefault();
                confirmBtn.click();
            } else if (selectedOption && currentQuiz !== 'center') {
                e.preventDefault();
                checkAnswer();
            }
        }
    });
}

// White-label branding
async function initMapBranding() {
    let brand = null;
    try {
        const cached = sessionStorage.getItem('geoatlas_branding');
        if (cached) {
            brand = JSON.parse(cached);
            applyBrandingToMap(brand);
        }
    } catch(e) {}

    try {
        const res = await fetch('/api/branding');
        if (res.ok) {
            brand = await res.json();
            sessionStorage.setItem('geoatlas_branding', JSON.stringify(brand));
            applyBrandingToMap(brand);
        }
    } catch(e) {}
}

function applyBrandingToMap(brand) {
    if (!brand) return;
    window.GEOATLAS_BRANDING = brand;
    const root = document.documentElement;
    if (brand.primary_color) {
        root.style.setProperty('--primary', brand.primary_color);
        root.style.setProperty('--primary-gradient', `linear-gradient(135deg, ${brand.primary_color} 0%, ${brand.primary_hover || brand.primary_color} 100%)`);
    }
    if (brand.primary_hover) {
        root.style.setProperty('--primary-dark', brand.primary_hover);
    }
    if (brand.accent_color) {
        root.style.setProperty('--accent-exam', brand.accent_color);
        root.style.setProperty('--accent-exam-gradient', `linear-gradient(135deg, ${brand.accent_color} 0%, ${brand.accent_hover || brand.accent_color} 100%)`);
    }
    const badge = document.querySelector('.panel-institution-badge');
    if (badge && brand.sub_title) {
        badge.textContent = brand.sub_title;
    }
    const groupNameEl = document.getElementById('exam-sidebar-group-name');
    if (groupNameEl && brand.university_short && groupNameEl.textContent === 'ЮФУ') {
        groupNameEl.textContent = brand.university_short;
    }
}
window.initMapBranding = initMapBranding;

window.addEventListener('load', function() {
    initMapBranding();
    initServerRegionContext();
    injectExamProctorStyles();
    setupQuizHotkeys();
    resetMapView();
    setTimeout(setupDistrictClickListeners, 400);
    setupMobileBottomSheetSwipe();
    updateStudentHeader();

    // Синхронизируем адаптивную панель слоёв карты (ПК >= 1024px: раскрыта; планшет/мобильные < 1024px: компактна)
    let lastDesktopViewport = window.innerWidth >= 1024;
    function syncResponsiveLayerControl(forceMobileCollapse) {
        const isDesktop = window.innerWidth >= 1024;
        const controls = window._geoatlasLayerControls || [];

        if (isDesktop) {
            document.body.classList.remove('ui-collapsed');
            const sidePanel = document.getElementById('quiz-controls');
            if (sidePanel) sidePanel.classList.remove('collapsed');
            const mobileOverlay = document.getElementById('mobile-nav-overlay');
            if (mobileOverlay && mobileOverlay.classList.contains('active')) {
                mobileOverlay.classList.remove('active');
                mobileOverlay.style.display = 'none';
            }
        }

        const map = getMapObject();
        if (map && typeof map.invalidateSize === 'function') {
            map.invalidateSize({ animate: false });
        }

        if (controls.length > 0) {
            controls.forEach(ctrl => {
                try {
                    if (isDesktop) {
                        ctrl.options.collapsed = false;
                        if (ctrl._map && typeof ctrl.expand === 'function') {
                            ctrl.expand();
                        } else if (ctrl._container) {
                            ctrl._container.classList.add('leaflet-control-layers-expanded');
                        }
                        if (ctrl._section) {
                            ctrl._section.style.height = null;
                            ctrl._section.classList.remove('leaflet-control-layers-scrollbar');
                        }
                    } else {
                        ctrl.options.collapsed = true;
                        if (ctrl._map && !ctrl._geoatlasMobileClickBound) {
                            ctrl._geoatlasMobileClickBound = true;
                            // Синтетический mouseenter перед нажатием может открыть список под пальцем.
                            L.DomEvent.off(ctrl.getContainer(), {
                                mouseenter: ctrl._expandSafely,
                                mouseleave: ctrl.collapse,
                            }, ctrl);
                            ctrl._map.on('click', function() {
                                if (window.innerWidth < 1024) {
                                    ctrl.collapse();
                                }
                            });
                        }
                        if (forceMobileCollapse && typeof ctrl.collapse === 'function') {
                            ctrl.collapse();
                        }
                    }
                } catch (e) {}
            });
        } else {
            const layersControl = document.querySelector('.leaflet-control-layers');
            if (layersControl) {
                if (isDesktop) {
                    layersControl.classList.add('leaflet-control-layers-expanded');
                } else if (forceMobileCollapse) {
                    layersControl.classList.remove('leaflet-control-layers-expanded');
                }
            }
        }
    }

    syncResponsiveLayerControl(true);
    setTimeout(function() { syncResponsiveLayerControl(!lastDesktopViewport); }, 350);

    let resizeLayerTimer = null;
    window.addEventListener('resize', function() {
        const nowDesktop = window.innerWidth >= 1024;
        const crossedBreakpoint = nowDesktop !== lastDesktopViewport;
        lastDesktopViewport = nowDesktop;
        if (crossedBreakpoint) {
            updateStudentHeader();
            syncResponsiveLayerControl(!nowDesktop);
        } else if (nowDesktop) {
            syncResponsiveLayerControl(false);
        }
        clearTimeout(resizeLayerTimer);
        resizeLayerTimer = setTimeout(function() {
            if (window.innerWidth >= 1024) {
                syncResponsiveLayerControl(false);
            }
        }, 160);
    });

    function checkMapRenderedAndHideLoader() {
        const map = getMapObject();
        if (map && (document.querySelector('.leaflet-tile-pane') || document.querySelector('.leaflet-overlay-pane'))) {
            hideMapLoader();
        } else {
            setTimeout(hideMapLoader, 200);
        }
    }
    setTimeout(checkMapRenderedAndHideLoader, 250);
    setTimeout(hideMapLoader, 2000);

    const urlParams = new URLSearchParams(window.location.search);
    const hasDuel = !!urlParams.get('duel');
    const hideWelcomeKey = `geoatlas_hide_welcome_${resolveRegionKey(window.location.pathname)}`;
    if (!hasDuel && !urlParams.get('passport') && !localStorage.getItem(hideWelcomeKey) && !localStorage.getItem('rostovMapHideWelcome')) {
        setTimeout(openWelcomeModal, 400);
    }

    const hasExam = urlParams.get('exam') === '1' || urlParams.get('session_id') || urlParams.get('mode') === 'exam_mixed';
    const regionParam = urlParams.get('region');

    const passportParam = (urlParams.get('passport') || '').replace(/\D/g, '').slice(0, 8);
    if (passportParam && !hasDuel && !hasExam) {
        const passportCenter = urlParams.get('center') || '';
        setTimeout(() => {
            if (typeof openTerritoryPassport === 'function') {
                openTerritoryPassport(passportParam, passportCenter);
            }
        }, 900);
    }

    if (hasExam) {
        initExamMode();
    } else {
        if (regionParam || window.currentRegionKey) {
            loadRegionData(regionParam || window.currentRegionKey);
        }
        setTimeout(checkAndApplySyncExamSession, 600);
    }
});

function renderSyncExamBanner(session, remainingSeconds) {
    let existing = document.getElementById('sync-exam-top-banner');
    if (existing) existing.remove();

    const mins = Math.floor(remainingSeconds / 60);
    const secs = remainingSeconds % 60;
    const timeStr = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    const regName = getRegionName(session.region_name || session.regionName || session.map_url || '');

    const bannerHtml = `
    <div id="sync-exam-top-banner" style="position: fixed; top: 0; left: 0; right: 0; z-index: 99999; background: linear-gradient(135deg, #1E1B4B 0%, #312E81 100%); color: #FFFFFF; padding: 10px 20px; display: flex; align-items: center; justify-content: space-between; box-shadow: 0 4px 20px rgba(0,0,0,0.35); border-bottom: 2px solid #8B5CF6; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
        <div style="display: flex; align-items: center; gap: 12px;">
            <span style="display: inline-block; width: 10px; height: 10px; border-radius: 50%; background: #EF4444; box-shadow: 0 0 10px #EF4444; animation: syncPulse 1.5s infinite;"></span>
            <div>
                <strong style="font-size: 13.5px; letter-spacing: 0.02em;">🔴 СИНХРОННЫЙ ЭКЗАМЕН ЮФУ • ${escapeHtml(regName)} • ГРУППА: ${escapeHtml(session.group_name || 'ВКР')}</strong>
                <div style="font-size: 11.5px; color: #CBD5E1;">Абсолютное серверное время • Режим контроля Anti-Cheat</div>
            </div>
        </div>
        <div style="display: flex; align-items: center; gap: 14px;">
            <div style="background: rgba(15, 23, 42, 0.7); padding: 5px 14px; border-radius: 6px; border: 1px solid rgba(255,255,255,0.18); font-family: monospace; font-size: 15px; font-weight: 800; color: #FBBF24;">
                ⏳ ${timeStr}
            </div>
            <button onclick="startSynchronousExamFromBanner()" style="background: linear-gradient(135deg, #7C3AED, #4F46E5); color: #FFF; border: none; font-size: 12.5px; font-weight: 700; padding: 7px 18px; border-radius: 6px; cursor: pointer; box-shadow: 0 2px 10px rgba(124,58,237,0.45); transition: opacity 0.2s;">
                🚀 Приступить к тестированию
            </button>
        </div>
    </div>
    <style>
        @keyframes syncPulse {
            0% { transform: scale(0.95); opacity: 0.8; }
            50% { transform: scale(1.15); opacity: 1; }
            100% { transform: scale(0.95); opacity: 0.8; }
        }
    </style>
    `;

    document.body.insertAdjacentHTML('afterbegin', bannerHtml);
}

function startSynchronousExamFromBanner() {
    const banner = document.getElementById('sync-exam-top-banner');
    if (banner) banner.style.display = 'none';

    initExamMode({
        region: window.currentSyncRegion || '',
        mode: window.currentSyncSessionMode || 'mixed',
        count: window.currentSyncQuestionCount || 15,
        timeLimit: window.currentSyncTimeLimit || 10,
        sessionId: currentSyncSessionId,
        groupName: currentSyncGroupName
    });
}

function renderExamExpiredModal(session) {
    const modalHtml = `
    <div style="position: fixed; inset: 0; background: rgba(15, 23, 42, 0.88); backdrop-filter: blur(8px); z-index: 100000; display: flex; align-items: center; justify-content: center; padding: 20px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
        <div style="background: #FFFFFF; border-radius: 16px; max-width: 480px; width: 100%; padding: 32px; text-align: center; box-shadow: 0 25px 50px -12px rgba(0,0,0,0.5);">
            <div style="font-size: 48px; margin-bottom: 12px;">⏰</div>
            <h3 style="font-size: 20px; color: #1E293B; margin-bottom: 8px; font-weight: 800;">Экзаменационная сессия завершена</h3>
            <p style="font-size: 14px; color: #64748B; line-height: 1.5; margin-bottom: 22px;">
                Время тестирования для учебной группы <b>«${session.group_name || 'ЮФУ'}»</b> полностью истекло в соответствии с сервером аттестации. Доступ к контрольной закрыт.
            </p>
            <button onclick="window.location.href='index.html'" style="background: #4F46E5; color: #FFF; border: none; font-size: 14px; font-weight: 700; padding: 10px 24px; border-radius: 8px; cursor: pointer;">
                Вернуться на главную GeoAtlas
            </button>
        </div>
    </div>
    `;
    document.body.insertAdjacentHTML('beforeend', modalHtml);
}

function renderSubmittedBanner(session) {
    const bannerHtml = `
    <div style="position: fixed; top: 0; left: 0; right: 0; z-index: 99999; background: #064E3B; color: #FFFFFF; padding: 12px 20px; display: flex; align-items: center; justify-content: space-between; border-bottom: 2px solid #10B981; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
        <div style="display: flex; align-items: center; gap: 10px;">
            <span style="font-size: 20px;">✅</span>
            <span style="font-size: 13.5px; font-weight: 600;">
                Вы завершили синхронную тренировку для группы «${session.group_name || 'ЮФУ'}». Аттестационная оценка не выставляется.
            </span>
        </div>
        <button onclick="window.location.href='index.html'" style="background: rgba(255,255,255,0.2); color: #FFF; border: 1px solid rgba(255,255,255,0.4); font-size: 12px; font-weight: 600; padding: 5px 14px; border-radius: 6px; cursor: pointer;">
            На главную
        </button>
    </div>
    `;
    document.body.insertAdjacentHTML('afterbegin', bannerHtml);
}

function startSyncHeartbeat(sessionId) {
    if (syncSessionHeartbeatTimer) clearInterval(syncSessionHeartbeatTimer);
    syncSessionHeartbeatTimer = setInterval(async () => {
        try {
            const res = await fetch(`/api/exam/active-session?session_id=${encodeURIComponent(sessionId)}`);
            if (res.ok) {
                const data = await res.json();
                if (!data || !data.session || data.session.status !== 'active' || data.session.session_id !== sessionId) {
                    clearInterval(syncSessionHeartbeatTimer);
                    if (isExamMode) {
                        alert('⏹️ Преподаватель завершил экзаменационную сессию. Ваши результаты зафиксированы.');
                        finishExamEarly(true);
                    }
                }
            }
        } catch (e) { /* Keep the current state until the server is reachable. */ }
    }, 4000);
}

async function checkAndApplySyncExamSession() {
    if (!getCurrentStudentInfo()) return;
    const urlParams = new URLSearchParams(window.location.search);
    const qSessionId = urlParams.get('session_id');
    const qGroup = urlParams.get('group');
    const qLimit = parseInt(urlParams.get('limit') || '0', 10);
    const qTime = parseInt(urlParams.get('time') || '0', 10);
    const qStart = parseInt(urlParams.get('start') || '0', 10);
    const qMode = urlParams.get('mode') || 'quiz';

    let session = null;
    let serverNow = Date.now();

    try {
        const res = await fetch('/api/exam/active-session' + (qSessionId ? `?session_id=${encodeURIComponent(qSessionId)}` : ''));
        if (res.ok) {
            const data = await res.json();
            if (data && data.session && data.session.status === 'active') {
                session = data.session;
                serverNow = data.current_server_time || Date.now();
            }
        }
    } catch (e) { return; }

    if (!session || session.status !== 'active') return;

    const student = getCurrentStudentInfo();
    const isUrlDriven = !!qSessionId;
    if (!student?.id || (qSessionId && session.session_id !== qSessionId)) return;

    const sessionRegion = session.region_name || session.regionName || urlParams.get('region') || session.map_url || session.mapUrl || '';
    window.currentSyncRegion = sessionRegion;

    const targetMapUrl = session.map_url || session.mapUrl;
    const currentFile = (window.location.pathname || '').split('/').pop() || '';
    const resolvedRegion = resolveRegionKey(sessionRegion);
    const expectedFile = targetMapUrl || `${resolvedRegion}_quiz_map.html`;

    if (isUrlDriven && currentFile && currentFile !== expectedFile && !currentFile.includes(resolvedRegion)) {
        window.location.href = `${expectedFile}${window.location.search}`;
        return;
    }

    const alreadySubmittedLocal = localStorage.getItem('sfedu_exam_submitted_' + student.id + '_' + session.session_id);
    const storageKey = getResultsStorageKey();
    if (alreadySubmittedLocal) {
        renderSubmittedBanner(session);
        return;
    }

    const sessionEndTime = session.started_at + (session.time_limit_minutes * 60 * 1000);
    const remainingSeconds = Math.max(0, Math.floor((sessionEndTime - serverNow) / 1000));

    if (remainingSeconds <= 0) {
        renderExamExpiredModal(session);
        return;
    }

    currentSyncSessionId = session.session_id;
    currentSyncGroupName = session.group_name;
    currentSyncTeacherId = session.teacher_id || session.teacherId || '';
    syncExamRemainingSec = remainingSeconds;
    window.currentSyncQuestionCount = session.questions_count || 15;
    window.currentSyncTimeLimit = session.time_limit_minutes || 10;
    window.currentSyncSessionMode = session.mode || 'quiz';

    renderSyncExamBanner(session, remainingSeconds);
    startSyncHeartbeat(session.session_id);

    if (isUrlDriven) {
        setTimeout(() => {
            startSynchronousExamFromBanner();
        }, 1200);
    }
}


// Achievements
var GEOATLAS_ACHIEVEMENTS = [
    {
        id: 'first_steps',
        aliasIds: ['kuban_expert'],
        icon: '🌱',
        title: 'Первые шаги',
        desc: 'Успешно завершить свое первое тестирование с результатом от 80%'
    },
    {
        id: 'geo_erudite',
        aliasIds: ['erudite'],
        icon: '🧠',
        title: 'Краевед-отличник',
        desc: 'Набрать максимальный балл в комплексном контрольном срезе'
    },
    {
        id: 'sniper',
        icon: '🎯',
        title: 'Снайпер по райцентрам',
        desc: '3 раза подряд указать центр района с погрешностью менее 15 км'
    },
    {
        id: 'hydrologist',
        icon: '🌊',
        title: 'Мастер топонимики',
        desc: 'Безошибочно определить все водные артерии и ключевые объекты гидрографии'
    },
    {
        id: 'speedrunner',
        icon: '⚡',
        title: 'Быстрый ум',
        desc: 'Сдать любой тест быстрее половины отведенного времени при точности > 80%'
    },
    {
        id: 'steel_nerves',
        icon: '🛡️',
        title: 'Неудержимый',
        desc: 'Сдать экзамен на 100% без единого срабатывания системы Anti-Cheat'
    },
    {
        id: 'don_master',
        icon: '🏆',
        title: 'Абсолютный триумф',
        desc: 'Сдать тестирование по Ростовской области или полигону РФ на 100% баллов'
    },
    {
        id: 'cartographer',
        icon: '🧩',
        title: 'Картографический гроссмейстер',
        desc: 'Собрать пазл региона с точностью 100% без штрафов'
    },
    {
        id: 'duel_master',
        icon: '⚔️',
        title: 'Гладиатор дуэлей',
        desc: 'Одержать победу в PvP-дуэли 1 на 1 против другого студента'
    }
];

function getUnlockedAchievements() {
    try {
        const raw = localStorage.getItem('geoatlas_achievements');
        return raw ? JSON.parse(raw) : {};
    } catch(e) {
        return {};
    }
}

function unlockAchievement(achievementId) {
    const ach = GEOATLAS_ACHIEVEMENTS.find(a => a.id === achievementId || (a.aliasIds && a.aliasIds.includes(achievementId)));
    if (!ach) return;

    const current = getUnlockedAchievements();
    if (current[ach.id] || (ach.aliasIds && ach.aliasIds.some(aid => current[aid]))) return;

    const dateStr = new Date().toLocaleDateString('ru-RU');
    current[ach.id] = {
        unlockedAt: dateStr,
        timestamp: Date.now()
    };
    if (ach.aliasIds) {
        ach.aliasIds.forEach(aid => {
            current[aid] = current[ach.id];
        });
    }
    try {
        localStorage.setItem('geoatlas_achievements', JSON.stringify(current));
    } catch(e) {}

    showAchievementToast(ach);
}

function showAchievementToast(ach) {
    let container = document.getElementById('geoatlas-achievement-toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'geoatlas-achievement-toast-container';
        container.style.cssText = 'position: fixed; bottom: 25px; right: 25px; z-index: 999999; display: flex; flex-direction: column; gap: 12px; pointer-events: none;';
        document.body.appendChild(container);
    }

    const toast = document.createElement('div');
    toast.className = 'achievement-toast-card';
    toast.style.cssText = 'pointer-events: auto; min-width: 320px; max-width: 400px; background: linear-gradient(135deg, #1E1B4B 0%, #0F172A 100%); border: 2px solid #F59E0B; border-radius: 16px; padding: 16px 20px; box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5), 0 0 25px rgba(245, 158, 11, 0.4); display: flex; align-items: center; gap: 16px; color: #F8FAFC; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; transform: translateX(120%); transition: transform 0.45s cubic-bezier(0.175, 0.885, 0.32, 1.275), opacity 0.4s ease; opacity: 0;';

    toast.innerHTML = `
        <div style="font-size: 38px; flex-shrink: 0; filter: drop-shadow(0 0 10px rgba(245, 158, 11, 0.6));">${ach.icon}</div>
        <div style="flex: 1;">
            <div style="font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 1px; color: #FBBF24;">✨ Достижение разблокировано!</div>
            <div style="font-size: 16px; font-weight: 700; color: #FFFFFF; margin-top: 2px;">${ach.title}</div>
            <div style="font-size: 12px; color: #94A3B8; margin-top: 3px; line-height: 1.3;">${ach.desc}</div>
        </div>
    `;

    container.appendChild(toast);

    try {
        const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        const now = audioCtx.currentTime;
        [523.25, 659.25, 783.99, 1046.50].forEach((freq, i) => {
            const osc = audioCtx.createOscillator();
            const gain = audioCtx.createGain();
            osc.type = 'triangle';
            osc.frequency.setValueAtTime(freq, now + i * 0.08);
            gain.gain.setValueAtTime(0.12, now + i * 0.08);
            gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.08 + 0.35);
            osc.connect(gain);
            gain.connect(audioCtx.destination);
            osc.start(now + i * 0.08);
            osc.stop(now + i * 0.08 + 0.35);
        });
    } catch(e) {}

    setTimeout(() => {
        toast.style.transform = 'translateX(0)';
        toast.style.opacity = '1';
    }, 50);

    setTimeout(() => {
        toast.style.transform = 'translateX(120%)';
        toast.style.opacity = '0';
        setTimeout(() => {
            if (toast.parentNode) toast.parentNode.removeChild(toast);
        }, 500);
    }, 5000);
}

async function openStudentProfileModal() {
    await syncQuizAuthSession();
    const student = getCurrentStudentInfo();
    if (!student || !student.email) {
        goToMainAuth();
        return;
    }

    document.body.classList.add('modal-open');
    document.body.style.overflow = 'hidden';

    const brand = window.GEOATLAS_BRANDING || { university_short: 'ЮФУ', allowed_email_domain: 'sfedu.ru' };
    const studentName = student.name || student.full_name || 'Пользователь';
    const studentGroup = student.group || '';
    const studentEmail = student.email;

    let modal = document.getElementById('student-dashboard-modal') || document.getElementById('student-achievements-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'student-dashboard-modal';
        modal.className = 'app-modal-overlay';
        modal.style.cssText = 'position: fixed; inset: 0; background: rgba(15, 23, 42, 0.88); backdrop-filter: blur(10px); z-index: 99999; display: flex; align-items: center; justify-content: center; padding: 16px; overflow-y: auto;';
        modal.onclick = (e) => {
            if (e.target === modal) closeStudentProfileModal();
        };
        modal.addEventListener('wheel', (e) => {
            e.stopPropagation();
        }, { passive: true });
        document.body.appendChild(modal);
    }

    modal.style.display = 'flex';

    if (['teacher', 'admin', 'dean'].includes(student.role)) {
        const roleLabels = { teacher: 'Преподаватель', admin: 'Администратор', dean: 'Руководитель / Деканат' };
        const roleLabel = roleLabels[student.role] || student.role;
        const canAdmin = student.role === 'admin' || student.role === 'dean';
        modal.innerHTML = `
            <div style="background: #0B1120; border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 24px; max-width: 620px; width: 100%; padding: 26px; box-shadow: 0 25px 60px rgba(0, 0, 0, 0.85); color: #F8FAFC; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:1px solid rgba(255,255,255,0.1);padding-bottom:16px;margin-bottom:18px;gap:12px;">
                    <div>
                        <div style="font-size:20px;font-weight:800;color:#FFFFFF;">${escapeHtml(studentName)}</div>
                        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:6px;font-size:12px;">
                            <span style="background:rgba(37,99,235,0.2);border:1px solid rgba(37,99,235,0.45);color:#93C5FD;padding:2px 8px;border-radius:6px;">🏛️ ${escapeHtml(roleLabel)}</span>
                            <span style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.14);color:#CBD5E1;padding:2px 8px;border-radius:6px;">✉️ ${escapeHtml(studentEmail)}</span>
                        </div>
                    </div>
                    <button onclick="closeStudentProfileModal()" style="background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);color:#94A3B8;font-size:22px;width:34px;height:34px;border-radius:8px;cursor:pointer;">&times;</button>
                </div>
                <p style="color:#CBD5E1;font-size:13.5px;line-height:1.5;margin:0 0 18px;">Управление группами, заданиями и проверкой работ доступно в кабинете преподавателя.</p>
                <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:18px;">
                    <a href="/education" class="btn btn-primary" style="text-decoration:none;">🎓 Учебные группы и задания</a>
                    <a href="/atlases" class="btn btn-secondary" style="text-decoration:none;color:#E2E8F0;">📚 Учебные атласы</a>
                    ${canAdmin ? '<a href="/admin" class="btn btn-secondary" style="text-decoration:none;color:#E2E8F0;">⚙️ Панель администратора</a>' : ''}
                </div>
                <div style="display:flex;justify-content:space-between;align-items:center;border-top:1px solid rgba(255,255,255,0.1);padding-top:14px;">
                    <button onclick="logoutStudent(); closeStudentProfileModal();" class="btn btn-secondary" style="border-color:rgba(239,68,68,0.4);color:#FCA5A5;font-size:12.5px;padding:8px 16px;">🚪 Выйти из аккаунта</button>
                    <button onclick="closeStudentProfileModal()" class="btn btn-secondary" style="font-size:13px;padding:8px 20px;">Закрыть</button>
                </div>
            </div>
        `;
        return;
    }

    const isRussiaEnabled = Boolean(window.GEOATLAS_FEATURES && window.GEOATLAS_FEATURES.russia_map_enabled);
    const loadingRegions = {
        rostov: { status: 'Загрузка...', avg_accuracy: null, tests_count: '…' },
        krasnodar: { status: 'Загрузка...', avg_accuracy: null, tests_count: '…' }
    };
    if (isRussiaEnabled) {
        loadingRegions.russia = { status: 'Загрузка...', avg_accuracy: null, tests_count: '…' };
    }
    renderQuizDashboardContent(modal, {
        student: { name: studentName, group: studentGroup, email: studentEmail },
        stats: { total_tests: '…', avg_accuracy: null, integrity: null },
        regions: loadingRegions,
        recent_history: [],
        loading: true
    });

    let dashboardError = 'Не удалось загрузить учебную статистику';
    try {
        const res = await fetch(`/api/student/dashboard?email=${encodeURIComponent(studentEmail)}&name=${encodeURIComponent(studentName)}`);
        if (res.ok) {
            const data = await res.json();
            renderQuizDashboardContent(modal, { ...data, loading: false });
            return;
        }
        dashboardError = res.status === 401 || res.status === 403 ? 'Нет доступа к учебной статистике' : `Ошибка сервера (${res.status})`;
    } catch(e) {
        dashboardError = 'Ошибка сети при загрузке статистики';
    }

    renderQuizDashboardContent(modal, {
        student: { name: studentName, group: studentGroup, email: studentEmail },
        stats: { total_tests: null, avg_accuracy: null, integrity: null },
        regions: loadingRegions,
        recent_history: [],
        loading: false,
        error: dashboardError
    });
}

function renderQuizDashboardContent(modal, data) {
    const brand = window.GEOATLAS_BRANDING || { university_short: 'ЮФУ' };
    const unlocked = getUnlockedAchievements();
    const unlockedCount = Object.keys(unlocked).length;
    const totalCount = GEOATLAS_ACHIEVEMENTS.length;
    const progressPct = Math.round((unlockedCount / totalCount) * 100);

    const stats = data.stats || {};
    const totalTests = stats.total_tests ?? 0;
    const avgAccuracy = stats.avg_accuracy;
    const integrity = stats.integrity ?? 100;
    const accuracyColor = avgAccuracy >= 80 ? '#34D399' : (avgAccuracy >= 60 ? '#FBBF24' : '#F87171');

    let achCardsHtml = '';
    GEOATLAS_ACHIEVEMENTS.forEach(ach => {
        const isUnlocked = !!unlocked[ach.id] || (ach.aliasIds && ach.aliasIds.some(aid => !!unlocked[aid]));
        const unlockInfo = unlocked[ach.id] || (ach.aliasIds && ach.aliasIds.map(aid => unlocked[aid]).find(Boolean)) || {};
        const cardStyle = isUnlocked
            ? 'background: linear-gradient(145deg, rgba(245, 158, 11, 0.16), rgba(30, 41, 59, 0.9)); border: 1.5px solid #F59E0B; box-shadow: 0 0 16px rgba(245, 158, 11, 0.22); opacity: 1;'
            : 'background: rgba(15, 23, 42, 0.6); border: 1px dashed rgba(255, 255, 255, 0.18); opacity: 0.45; filter: grayscale(1);';
        const badgeHtml = isUnlocked
            ? `<span style="background: rgba(245, 158, 11, 0.2); color: #FBBF24; border: 1px solid #F59E0B; padding: 2px 7px; border-radius: 6px; font-size: 10.5px; font-weight: 700;">Разблокировано • ${escapeHtml(unlockInfo.unlockedAt || 'OK')}</span>`
            : `<span style="background: rgba(255, 255, 255, 0.05); color: #94A3B8; border: 1px solid rgba(255, 255, 255, 0.1); padding: 2px 7px; border-radius: 6px; font-size: 10.5px;">🔒 Закрыто</span>`;

        achCardsHtml += `
            <div style="${cardStyle} border-radius: 14px; padding: 14px; display: flex; flex-direction: column; gap: 8px;">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <div style="font-size: 26px;">${ach.icon}</div>
                    ${badgeHtml}
                </div>
                <div>
                    <div style="font-size: 14px; font-weight: 700; color: #F8FAFC;">${escapeHtml(ach.title)}</div>
                    <div style="font-size: 11.5px; color: #94A3B8; margin-top: 3px; line-height: 1.35;">${escapeHtml(ach.desc)}</div>
                </div>
            </div>
        `;
    });

    const regionsData = data.regions || {};
    const isRussiaEnabled = Boolean(window.GEOATLAS_FEATURES && window.GEOATLAS_FEATURES.russia_map_enabled);
    const regionList = [
        {
            key: 'rostov',
            name: 'Ростовская область',
            tag: 'Пилотный полигон ЮФО • 55 районов',
            icon: '🌻',
            url: 'rostov_quiz_map.html',
            gradient: 'linear-gradient(90deg, #2563EB, #10B981)',
            data: regionsData.rostov || { avg_accuracy: null, tests_count: 0, status: 'Нет данных' }
        },
        {
            key: 'krasnodar',
            name: 'Краснодарский край',
            tag: 'Кубань и Черноморье • 44 округа',
            icon: '🍇',
            url: 'krasnodar_quiz_map.html',
            gradient: 'linear-gradient(90deg, #F59E0B, #10B981)',
            data: regionsData.krasnodar || { avg_accuracy: null, tests_count: 0, status: 'Нет данных' }
        }
    ];
    if (isRussiaEnabled) {
        regionList.push({
            key: 'russia',
            name: 'Российская Федерация',
            tag: 'Общероссийский срез • 89 субъектов',
            icon: '🇷🇺',
            url: 'russia_quiz_map.html',
            gradient: 'linear-gradient(90deg, #6366F1, #38BDF8)',
            data: regionsData.russia || { avg_accuracy: null, tests_count: 0, status: 'Нет данных' }
        });
    }

    let regionsHtml = regionList.map(r => {
        const reg = r.data;
        const acc = reg.avg_accuracy;
        const status = reg.status || 'Нет данных';
        return `
            <div style="background: rgba(255, 255, 255, 0.03); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; padding: 14px 18px; display: flex; flex-direction: column; gap: 8px; margin-bottom: 10px;">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <span style="font-size: 20px;">${r.icon}</span>
                        <div>
                            <span style="font-size: 14.5px; font-weight: 700; color: #F1F5F9;">${escapeHtml(r.name)}</span>
                            <div style="font-size: 11.5px; color: #64748B;">${escapeHtml(r.tag)}</div>
                        </div>
                    </div>
                    <span style="font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: 6px; background: rgba(16, 185, 129, 0.18); color: #34D399; border: 1px solid rgba(16, 185, 129, 0.4);">${escapeHtml(status)}</span>
                </div>
                <div style="width: 100%; height: 9px; background: rgba(255, 255, 255, 0.08); border-radius: 999px; overflow: hidden;">
                    <div style="width: ${acc ?? 0}%; height: 100%; background: ${r.gradient}; border-radius: 999px;"></div>
                </div>
                <div style="display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: #94A3B8;">
                    <span>Точность: <strong style="color: #FFFFFF;">${acc == null ? 'Нет данных' : acc + '%'}</strong> • Попыток: <strong>${reg.tests_count ?? 0}</strong></span>
                    <a href="${r.url}" class="btn btn-secondary" style="font-size: 11px; padding: 3px 8px; border-radius: 6px; text-decoration: none; color: #E2E8F0;">К карте →</a>
                </div>
            </div>
        `;
    }).join('');

    let historyRowsHtml = '';
    const history = data.recent_history || [];
    if (history.length > 0) {
        historyRowsHtml = history.map(item => `
            <tr>
                <td style="font-size: 11px; color: #94A3B8; padding: 8px;">${escapeHtml(item.date || '—')}</td>
                <td style="font-weight: 600; color: #FFFFFF; padding: 8px;">${escapeHtml(item.quiz_type || 'Тестирование')}<br><small style="color: #94A3B8;">Регион: ${escapeHtml(({ rostov: 'Ростовская область', krasnodar: 'Краснодарский край', russia: 'Россия' })[item.region] || 'Не определено')} · ${escapeHtml(item.verification_status === 'verified_exam' ? 'Проверено' : 'Тренировка / непроверено')}</small></td>
                <td style="padding: 8px;">${escapeHtml(item.score)} / ${escapeHtml(item.max_score || 10)}</td>
                <td style="padding: 8px; font-weight: 700; color: ${(item.accuracy >= 80) ? '#34D399' : (item.accuracy >= 60 ? '#FBBF24' : '#F87171')};">${escapeHtml(item.accuracy)}%</td>
                <td style="color: #94A3B8; font-size: 12px; padding: 8px;">${escapeHtml(item.time_spent || '—')}</td>
                <td style="padding: 8px;"><span style="font-size: 11px; padding: 2px 6px; border-radius: 4px; background: rgba(16, 185, 129, 0.15); color: #34D399;">${item.violations ? '⚠️ ' + item.violations + ' нар.' : '🛡️ Чисто'}</span></td>
            </tr>
        `).join('');
    } else {
        historyRowsHtml = `<tr><td colspan="6" style="text-align: center; color: #64748B; padding: 18px 8px;">История прохождений пока пуста. Пройдите любой тест, чтобы зафиксировать результат.</td></tr>`;
    }

    modal.innerHTML = `
        <div style="background: #0B1120; border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 24px; max-width: 860px; width: 100%; max-height: 90vh; overflow-y: auto; padding: 26px; box-shadow: 0 25px 60px rgba(0, 0, 0, 0.85); color: #F8FAFC; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
            <div style="display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 1px solid rgba(255, 255, 255, 0.1); padding-bottom: 18px; margin-bottom: 20px;">
                <div style="display: flex; align-items: center; gap: 16px;">
                    <div style="width: 54px; height: 54px; border-radius: 14px; background: linear-gradient(135deg, var(--primary, #2563EB), var(--accent-exam, #7C3AED)); display: flex; align-items: center; justify-content: center; font-size: 26px;">🎓</div>
                    <div>
                        <div style="font-size: 22px; font-weight: 800; color: #FFFFFF; line-height: 1.25; margin-bottom: 4px;">${escapeHtml(data.student.name)}</div>
                        <div style="display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 12px;">
                            <span style="background: rgba(37, 99, 235, 0.16); border: 1px solid rgba(37, 99, 235, 0.4); color: #93C5FD; padding: 2px 8px; border-radius: 6px;">👥 ${escapeHtml(data.student.group || 'Группа не указана')}</span>
                            <span style="background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.14); color: #CBD5E1; padding: 2px 8px; border-radius: 6px;">✉️ ${escapeHtml(data.student.email || '')}</span>
                            <span style="background: rgba(16, 185, 129, 0.16); border: 1px solid rgba(16, 185, 129, 0.4); color: #6EE7B7; padding: 2px 8px; border-radius: 6px;">🛡️ Верифицирован (${escapeHtml(brand.university_short || 'ВУЗ')})</span>
                        </div>
                    </div>
                </div>
                <button onclick="closeStudentProfileModal()" style="background: rgba(255, 255, 255, 0.05); border: 1px solid rgba(255, 255, 255, 0.1); color: #94A3B8; font-size: 24px; width: 34px; height: 34px; border-radius: 8px; cursor: pointer;">&times;</button>
            </div>

            ${data.error ? `<div role="alert" style="padding: 12px; margin-bottom: 16px; border: 1px solid #F87171; border-radius: 10px;">${escapeHtml(data.error)} <button type="button" onclick="openStudentProfileModal()">Повторить</button></div>` : ''}

            <!-- МИНИ-KPI -->
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin-bottom: 22px;">
                <div style="background: rgba(255, 255, 255, 0.03); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 12px; padding: 12px;">
                    <div style="font-size: 11px; color: #94A3B8; text-transform: uppercase;">📝 Всего тестов</div>
                    <div style="font-size: 22px; font-weight: 800; color: #FFFFFF; margin-top: 4px;">${totalTests ?? 'Нет данных'}</div>
                </div>
                <div style="background: rgba(255, 255, 255, 0.03); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 12px; padding: 12px;">
                    <div style="font-size: 11px; color: #94A3B8; text-transform: uppercase;">🎯 Точность</div>
                    <div style="font-size: 22px; font-weight: 800; color: ${accuracyColor}; margin-top: 4px;">${avgAccuracy == null ? 'Нет данных' : avgAccuracy + '%'}</div>
                </div>
                <div style="background: rgba(255, 255, 255, 0.03); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 12px; padding: 12px;">
                    <div style="font-size: 11px; color: #94A3B8; text-transform: uppercase;">🏆 Ачивки</div>
                    <div style="font-size: 22px; font-weight: 800; color: #F59E0B; margin-top: 4px;">${unlockedCount} / ${totalCount}</div>
                </div>
            </div>

            ${data.stats?.result_categories ? `<p style="font-size: 12px; color: #CBD5E1; margin: -10px 0 20px;">Подтверждённые: ${data.stats.result_categories.verified_exam}; тренировки: ${data.stats.result_categories.practice_unverified}; исторические / непроверенные: ${data.stats.result_categories.legacy_unverified}. Порог освоения: ${data.stats.mastery_threshold_pct}% средней точности.</p>` : ''}

            <!-- РЕГИОНЫ -->
            <div style="margin-bottom: 22px;">
                <h4 style="font-size: 14.5px; font-weight: 700; color: #F8FAFC; margin: 0 0 10px 0;">🗺️ Освоение учебных регионов</h4>
                ${regionsHtml}
            </div>

            <!-- ВИТРИНА АЧИВОК -->
            <div style="margin-bottom: 22px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <h4 style="font-size: 14.5px; font-weight: 700; color: #F8FAFC; margin: 0;">🏅 Витрина достижений (${unlockedCount} из ${totalCount})</h4>
                    <span style="font-size: 12px; color: #F59E0B; font-weight: 700;">${progressPct}%</span>
                </div>
                <div style="width: 100%; height: 6px; background: rgba(255, 255, 255, 0.08); border-radius: 999px; overflow: hidden; margin-bottom: 12px;">
                    <div style="width: ${progressPct}%; height: 100%; background: linear-gradient(90deg, #F59E0B, #10B981);"></div>
                </div>
                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px;">
                    ${achCardsHtml}
                </div>
            </div>

            <!-- ИСТОРИЯ СДАЧИ -->
            <div style="margin-bottom: 20px;">
                <h4 style="font-size: 14.5px; font-weight: 700; color: #F8FAFC; margin: 0 0 10px 0;">📜 История сданных тестов</h4>
                <div style="overflow-x: auto; background: rgba(255, 255, 255, 0.02); border: 1px solid rgba(255, 255, 255, 0.07); border-radius: 12px;">
                    <table style="width: 100%; border-collapse: collapse; font-size: 12px;">
                        <thead>
                            <tr style="border-bottom: 1px solid rgba(255, 255, 255, 0.1); color: #64748B;">
                                <th style="padding: 8px; text-align: left;">Дата</th>
                                <th style="padding: 8px; text-align: left;">Тест</th>
                                <th style="padding: 8px; text-align: left;">Баллы</th>
                                <th style="padding: 8px; text-align: left;">Точность</th>
                                <th style="padding: 8px; text-align: left;">Время</th>
                                <th style="padding: 8px; text-align: left;">Статус</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${historyRowsHtml}
                        </tbody>
                    </table>
                </div>
            </div>

            <div style="display: flex; justify-content: space-between; align-items: center; border-top: 1px solid rgba(255, 255, 255, 0.1); padding-top: 16px; margin-top: 20px;">
                <button onclick="logoutStudent(); closeStudentProfileModal();" class="btn btn-secondary" style="border-color: rgba(239, 68, 68, 0.4); color: #FCA5A5; font-size: 12.5px; padding: 8px 16px; cursor: pointer; border-radius: 8px; background: rgba(239, 68, 68, 0.1);">
                    🚪 Выйти из аккаунта
                </button>
                <button onclick="openWeaknessHeatmapModal()" class="btn btn-secondary" 
                        style="border-color: rgba(245, 158, 11, 0.5); color: #FBBF24; 
                               background: rgba(245, 158, 11, 0.1); font-size: 12.5px; 
                               padding: 8px 16px; cursor: pointer; border-radius: 8px; 
                               margin: 0 auto;">
                    🔥 Мои слабые места
                </button>
                <button onclick="closeStudentProfileModal()" class="btn btn-primary" style="background: linear-gradient(135deg, var(--primary, #2563EB), var(--primary-dark, #1D4ED8)); color: #FFFFFF !important; font-size: 13px; font-weight: 700; padding: 8px 24px; border-radius: 8px; border: none; cursor: pointer; box-shadow: 0 4px 12px rgba(37,99,235,0.35);">
                    Закрыть
                </button>
            </div>
        </div>
    `;
}

function closeStudentProfileModal() {
    const modal = document.getElementById('student-dashboard-modal') || document.getElementById('student-achievements-modal');
    if (modal) modal.style.display = 'none';
    document.body.classList.remove('modal-open');
    document.body.style.overflow = '';
}

// Student mistakes heatmap
var _heatmapOriginalStyles = [];
var _heatmapActive = false;
window._heatmapByObject = {};

async function openWeaknessHeatmapModal() {
    const student = getCurrentStudentInfo();
    if (!student || !student.email) {
        alert('Войдите в аккаунт для просмотра статистики ошибок');
        return;
    }

    closeStudentProfileModal();

    let modal = document.getElementById('weakness-heatmap-modal');
    if (modal) modal.remove();
    modal = document.createElement('div');
    modal.id = 'weakness-heatmap-modal';
    modal.style.cssText = 'position:fixed;inset:0;background:rgba(15,23,42,0.88);backdrop-filter:blur(10px);z-index:99999;display:flex;align-items:center;justify-content:center;padding:16px;overflow-y:auto;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;';
    modal.onclick = (e) => { if (e.target === modal) modal.remove(); };
    document.body.appendChild(modal);

    // Заглушка пока грузится
    modal.innerHTML = `
        <div style="background:#0B1120;border:1px solid rgba(255,255,255,0.12);border-radius:24px;max-width:720px;width:100%;padding:32px;color:#F8FAFC;text-align:center;">
            <div style="font-size:44px;margin-bottom:12px;">🔥</div>
            <div style="font-size:16px;color:#F8FAFC;">Анализируем ваши ответы...</div>
        </div>
    `;

    try {
        const res = await fetch(`/api/student/heatmap?email=${encodeURIComponent(student.email)}`);
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const data = await res.json();
        renderWeaknessModal(modal, data, student);
    } catch (e) {
        modal.innerHTML = `
            <div style="background:#0B1120;border:1px solid rgba(239,68,68,0.4);border-radius:24px;max-width:520px;width:100%;padding:32px;color:#F8FAFC;text-align:center;">
                <div style="font-size:44px;margin-bottom:12px;">⚠️</div>
                <div style="font-size:16px;font-weight:700;color:#FCA5A5;margin-bottom:6px;">Не удалось загрузить статистику</div>
                <div style="font-size:13px;color:#94A3B8;margin-bottom:20px;">${escapeHtml(e.message || 'Ошибка сервера')}</div>
                <button onclick="document.getElementById('weakness-heatmap-modal').remove()" 
                        style="background:#2563EB;color:#FFF;border:none;padding:10px 24px;border-radius:8px;font-size:13px;font-weight:700;cursor:pointer;">
                    Закрыть
                </button>
            </div>
        `;
    }
}

function renderWeaknessModal(modal, data, student) {
    const totalTests = data.total_tests || 0;
    const problematic = data.top_problematic || [];
    const byType = data.by_type || {};
    const masteredCount = data.mastered_count || 0;
    const problematicCount = data.problematic_count || 0;

    // Сохраняем для доступа из popup и карты
    window._heatmapByObject = data.by_object || {};

    // Заголовки типов на русском
    const typeNames = {
        district: '🗺️ Районы (силуэты)',
        river: '🌊 Реки',
        center: '📍 Центры',
        neighbor: '🔗 Топология',
        puzzle: '🧩 Пазл'
    };

    // Пустое состояние
    if (totalTests === 0) {
        modal.innerHTML = `
            <div style="background:#0B1120;border:1px solid rgba(255,255,255,0.12);border-radius:24px;max-width:520px;width:100%;padding:36px;color:#F8FAFC;text-align:center;">
                <div style="font-size:56px;margin-bottom:14px;">📭</div>
                <div style="font-size:18px;font-weight:800;color:#F8FAFC;margin-bottom:6px;">Пока нет данных</div>
                <div style="font-size:13px;color:#94A3B8;line-height:1.5;margin-bottom:24px;">
                    Пройдите хотя бы один тест на карте, чтобы увидеть персональную карту слабых мест и рекомендации.
                </div>
                <button onclick="document.getElementById('weakness-heatmap-modal').remove()" 
                        style="background:linear-gradient(135deg,#2563EB,#1D4ED8);color:#FFF;border:none;padding:11px 28px;border-radius:10px;font-size:13.5px;font-weight:700;cursor:pointer;box-shadow:0 4px 14px rgba(37,99,235,0.35);">
                    Понятно
                </button>
            </div>
        `;
        return;
    }

    // Топ проблемных объектов
    let topListHtml = '';
    if (problematic.length > 0) {
        topListHtml = problematic.map((obj, idx) => {
            const rank = idx + 1;
            const rankColors = ['#EF4444', '#F59E0B', '#7C3AED', '#6366F1', '#64748B'];
            const rankColor = rankColors[Math.min(idx, rankColors.length - 1)];
            const accColor = obj.accuracy >= 85 ? '#34D399' : obj.accuracy >= 50 ? '#FBBF24' : '#F87171';
            return `
                <div style="display:flex;align-items:center;gap:12px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:10px 14px;margin-bottom:8px;">
                    <div style="width:32px;height:32px;border-radius:8px;background:${rankColor}22;border:1px solid ${rankColor};color:${rankColor};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:13px;flex-shrink:0;">
                        #${rank}
                    </div>
                    <div style="flex:1;min-width:0;">
                        <div style="font-size:13.5px;font-weight:700;color:#F8FAFC;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(obj.name)}</div>
                        <div style="font-size:11.5px;color:#94A3B8;margin-top:2px;">
                            ${typeNames[obj.type] || obj.type} • ошибок: <b style="color:#FCA5A5;">${obj.errors}</b>
                        </div>
                    </div>
                    <div style="text-align:right;flex-shrink:0;">
                        <div style="font-size:18px;font-weight:800;color:${accColor};">${obj.accuracy != null ? `${obj.accuracy}%` : '—'}</div>
                        <div style="font-size:10.5px;color:#64748B;">${obj.accuracy != null ? 'точность' : 'по ошибкам'}</div>
                    </div>
                </div>
            `;
        }).join('');
    } else {
        topListHtml = `
            <div style="text-align:center;padding:24px;background:rgba(16,185,129,0.08);border:1px solid rgba(16,185,129,0.3);border-radius:12px;color:#34D399;font-size:13px;font-weight:600;">
                🎉 Отлично! Серьёзных пробелов не обнаружено
            </div>
        `;
    }

    // Статистика по типам
    let typeStatsHtml = '';
    Object.entries(byType).forEach(([type, stat]) => {
        const errs = stat.errors || 0;
        const tests = stat.total_tests || 0;
        if (tests === 0) return;
        const errRate = Math.round((errs / Math.max(1, tests * 10)) * 100);
        const barColor = errRate > 30 ? '#EF4444' : errRate > 15 ? '#F59E0B' : '#10B981';
        typeStatsHtml += `
            <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:10px 12px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                        <span style="font-size:12px;font-weight:700;color:#CBD5E1;">${typeNames[type] || type}</span>
                        <span style="font-size:11.5px;color:${barColor};font-weight:700;">${errs} ${errs % 10 === 1 && errs % 100 !== 11 ? 'ошибка' : (errs % 10 >= 2 && errs % 10 <= 4 && (errs % 100 < 10 || errs % 100 >= 20) ? 'ошибки' : 'ошибок')} / ${tests} ${tests % 10 === 1 && tests % 100 !== 11 ? 'тест' : (tests % 10 >= 2 && tests % 10 <= 4 && (tests % 100 < 10 || tests % 100 >= 20) ? 'теста' : 'тестов')}</span>
                    </div>
                <div style="width:100%;height:5px;background:rgba(255,255,255,0.08);border-radius:999px;overflow:hidden;">
                    <div style="width:${Math.min(100, errRate)}%;height:100%;background:${barColor};border-radius:999px;"></div>
                </div>
            </div>
        `;
    });

    // Кнопка «Показать на карте» — только если мы на карте и есть районы
    const map = typeof getMapObject === 'function' ? getMapObject() : null;
    const hasMap = !!map;
    const hasDistrictErrors = Object.values(data.by_object || {}).some(o => o.type === 'district');
    
    let actionButton = '';
    if (hasMap && hasDistrictErrors) {
        actionButton = `
            <button onclick="startHeatmapMode(window._heatmapByObject)" 
                    style="flex:1;padding:12px;background:linear-gradient(135deg,#EF4444,#F59E0B);border:none;border-radius:10px;color:#FFF;font-size:13.5px;font-weight:800;cursor:pointer;box-shadow:0 4px 16px rgba(239,68,68,0.4);">
                🗺️ Показать на карте
            </button>
        `;
    } else if (!hasMap) {
        // На index.html — ссылки на карты
        actionButton = `
            <a href="rostov_quiz_map.html" style="flex:1;padding:12px;background:linear-gradient(135deg,#2563EB,#1D4ED8);border:none;border-radius:10px;color:#FFF;font-size:13.5px;font-weight:800;text-align:center;text-decoration:none;display:inline-block;">
                🌻 Открыть Ростовскую область
            </a>
        `;
    }

    modal.innerHTML = `
        <div style="background:#0B1120;border:1px solid rgba(255,255,255,0.12);border-radius:24px;max-width:720px;width:100%;padding:28px;box-shadow:0 25px 60px rgba(0,0,0,0.85);color:#F8FAFC;">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:20px;">
                <div style="display:flex;align-items:center;gap:14px;">
                    <div style="width:52px;height:52px;border-radius:14px;background:linear-gradient(135deg,#EF4444,#F59E0B);display:flex;align-items:center;justify-content:center;font-size:26px;box-shadow:0 0 20px rgba(239,68,68,0.4);">🔥</div>
                    <div>
                        <h3 style="margin:0;font-size:20px;font-weight:800;color:#FFFFFF;letter-spacing:-0.3px;">Мои слабые места</h3>
                        <div style="font-size:12.5px;color:#94A3B8;margin-top:3px;">
                            ${escapeHtml(student.name)} • ${totalTests} тестов • обновлено ${escapeHtml(data.last_updated || '')}
                        </div>
                    </div>
                </div>
                <button onclick="document.getElementById('weakness-heatmap-modal').remove()" 
                        style="background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);color:#94A3B8;font-size:22px;width:34px;height:34px;border-radius:8px;cursor:pointer;">
                    &times;
                </button>
            </div>

            <!-- Мини-KPI -->
            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:22px;">
                <div style="background:rgba(239,68,68,0.1);border:1px solid rgba(239,68,68,0.3);border-radius:12px;padding:12px;text-align:center;">
                    <div style="font-size:22px;font-weight:800;color:#F87171;">${problematicCount}</div>
                    <div style="font-size:11px;color:#94A3B8;text-transform:uppercase;margin-top:2px;">Проблемных</div>
                </div>
                <div style="background:rgba(16,185,129,0.1);border:1px solid rgba(16,185,129,0.3);border-radius:12px;padding:12px;text-align:center;">
                    <div style="font-size:22px;font-weight:800;color:#34D399;">${masteredCount}</div>
                    <div style="font-size:11px;color:#94A3B8;text-transform:uppercase;margin-top:2px;">Освоено</div>
                </div>
                <div style="background:rgba(37,99,235,0.1);border:1px solid rgba(37,99,235,0.3);border-radius:12px;padding:12px;text-align:center;">
                    <div style="font-size:22px;font-weight:800;color:#93C5FD;">${Object.keys(data.by_object || {}).length}</div>
                    <div style="font-size:11px;color:#94A3B8;text-transform:uppercase;margin-top:2px;">Всего объектов</div>
                </div>
            </div>

            <!-- Топ ошибок -->
            <div style="margin-bottom:20px;">
                <h4 style="margin:0 0 10px 0;font-size:14px;font-weight:700;color:#F8FAFC;">
                    🎯 Топ-${problematic.length || 5} сложных объектов
                </h4>
                ${topListHtml}
            </div>

            <!-- Статистика по типам -->
            ${typeStatsHtml ? `
            <div style="margin-bottom:20px;">
                <h4 style="margin:0 0 10px 0;font-size:14px;font-weight:700;color:#F8FAFC;">
                    📊 По категориям
                </h4>
                <div style="display:grid;grid-template-columns:1fr;gap:8px;">
                    ${typeStatsHtml}
                </div>
            </div>
            ` : ''}

            <!-- Рекомендация -->
            ${problematic.length > 0 ? `
            <div style="background:linear-gradient(135deg,rgba(124,58,237,0.15),rgba(239,68,68,0.1));border:1px solid rgba(124,58,237,0.35);border-radius:12px;padding:14px;margin-bottom:20px;">
                <div style="font-size:12.5px;color:#E0E7FF;line-height:1.55;">
                    <b style="color:#C4B5FD;">💡 Рекомендация:</b><br>
                    Сфокусируйтесь на изучении: <b>${problematic.slice(0,3).map(p => escapeHtml(p.name)).join(', ')}</b>. 
                    Откройте режим обучения и пройдите по этим объектам 2-3 раза подряд.
                </div>
            </div>
            ` : ''}

            <!-- Кнопки -->
            <div style="display:flex;gap:10px;">
                <button onclick="document.getElementById('weakness-heatmap-modal').remove()" 
                        style="flex:1;padding:12px;background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.15);border-radius:10px;color:#CBD5E1;font-size:13.5px;font-weight:600;cursor:pointer;">
                    Закрыть
                </button>
                ${actionButton}
            </div>
        </div>
    `;
}

function startHeatmapMode(byObjectJson) {
    const modal = document.getElementById('weakness-heatmap-modal');
    if (modal) modal.remove();

    const map = getMapObject();
    if (!map) {
        alert('Карта не загружена');
        return;
    }

    let byObject = byObjectJson;
    if (typeof byObject === 'string') {
        try {
            byObject = JSON.parse(byObject);
        } catch (e) {
            alert('Ошибка данных heatmap');
            return;
        }
    }
    if (!byObject && window._heatmapByObject) {
        byObject = window._heatmapByObject;
    }
    window._heatmapByObject = byObject;

    if (!byObject || Object.keys(byObject).length === 0) {
        alert('Нет данных для отображения');
        return;
    }

    exitHeatmapMode(); // сброс предыдущего

    _heatmapActive = true;
    _heatmapOriginalStyles = [];

    // Перекрашиваем полигоны в соответствии с точностью ответов
    const mapLayers = [];
    map.eachLayer(layer => {
        if (layer.feature && layer.feature.properties) {
            const props = layer.feature.properties;
            if (props.is_district_layer === 1 || (layer.feature.geometry && layer.feature.geometry.type && layer.feature.geometry.type.includes('Polygon') && (props.display_name || props.NAME_RU || props.NAME_1 || props.NAME))) {
                mapLayers.push(layer);
            }
        }
    });

    mapLayers.forEach(layer => {
        const props = layer.feature.properties;
        const layerName = props.display_name || props.NAME_RU || props.NAME_1 || props.NAME || '';
        
        // Сохраняем оригинальный стиль
        _heatmapOriginalStyles.push({
            layer: layer,
            color: (layer.options && layer.options.color) || '#2E8B57',
            weight: (layer.options && layer.options.weight) || 2,
            fillColor: (layer.options && layer.options.fillColor) || '#90EE90',
            fillOpacity: (layer.options && layer.options.fillOpacity) || 0.25,
            dashArray: (layer.options && layer.options.dashArray) || '5, 5'
        });

        // Ищем данные по объекту (нормализация имени)
        let objectData = byObject[layerName];
        if (!objectData) {
            const targetNorm = typeof normalizeDistrictName === 'function' ? normalizeDistrictName(layerName) : layerName.toLowerCase();
            const targetSimple = layerName.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
            for (const [key, val] of Object.entries(byObject)) {
                const keyNorm = typeof normalizeDistrictName === 'function' ? normalizeDistrictName(key) : key.toLowerCase();
                const keySimple = key.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
                if (keyNorm === targetNorm || keySimple === targetSimple || 
                    keySimple.includes(targetSimple) || targetSimple.includes(keySimple)) {
                    objectData = val;
                    break;
                }
            }
        }

        let color, fillColor, fillOpacity;
        if (objectData) {
            const acc = objectData.accuracy || 0;
            if (acc >= 85) {
                color = '#10B981'; fillColor = '#6EE7B7'; fillOpacity = 0.7;
            } else if (acc >= 50) {
                color = '#F59E0B'; fillColor = '#FCD34D'; fillOpacity = 0.7;
            } else {
                color = '#EF4444'; fillColor = '#FCA5A5'; fillOpacity = 0.75;
            }
        } else {
            // Нет данных — серый
            color = '#94A3B8'; fillColor = '#E2E8F0'; fillOpacity = 0.4;
        }

        try {
            layer.setStyle({
                color: color,
                weight: 2.5,
                fillColor: fillColor,
                fillOpacity: fillOpacity,
                dashArray: null
            });
            if (layer.bringToFront) layer.bringToFront();
        } catch(e) {}
    });

    renderHeatmapLegend(map);
    showHeatmapToast();
}

function exitHeatmapMode() {
    if (!_heatmapActive) return;
    _heatmapActive = false;
    _heatmapOriginalStyles.forEach(item => {
        try {
            item.layer.setStyle({
                color: item.color,
                weight: item.weight,
                fillColor: item.fillColor,
                fillOpacity: item.fillOpacity,
                dashArray: item.dashArray
            });
        } catch(e) {}
    });
    _heatmapOriginalStyles = [];
    
    restoreAtlasLegend(getMapObject());
    const toast = document.getElementById('heatmap-toast');
    if (toast) toast.remove();
}

function restoreAtlasLegend(map) {
    const items = document.getElementById('map-legend-items');
    if (map && items && window.setGeoAtlasMapLegend) {
        window.setGeoAtlasMapLegend(map, JSON.parse(items.textContent));
    }
}

function renderHeatmapLegend(map) {
    window.setGeoAtlasMapLegend(map, [
        { color: '#6EE7B7', label: 'Освоено (≥85% точности)' },
        { color: '#FCD34D', label: 'В процессе (50–84%)' },
        { color: '#FCA5A5', label: 'Слабое место (<50%)' },
        { color: '#E2E8F0', label: 'Не встречался в тестах' },
    ], {
        title: 'Карта слабых мест',
        action: { label: 'Выйти', onClick: exitHeatmapMode },
    });
}

function showHeatmapToast() {
    const oldToast = document.getElementById('heatmap-toast');
    if (oldToast) oldToast.remove();

    const toast = document.createElement('div');
    toast.id = 'heatmap-toast';
    toast.style.cssText = 'position:fixed;top:80px;left:50%;transform:translateX(-50%);z-index:10001;background:linear-gradient(135deg,#EF4444,#F59E0B);color:#FFF;padding:12px 24px;border-radius:12px;font-size:13.5px;font-weight:700;box-shadow:0 8px 24px rgba(239,68,68,0.5);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;animation:fadeInToast 0.3s ease;';
    toast.textContent = '🔥 Режим анализа ошибок включён';
    document.body.appendChild(toast);
    
    // CSS-анимация если ещё нет
    if (!document.getElementById('heatmap-animations')) {
        const style = document.createElement('style');
        style.id = 'heatmap-animations';
        style.textContent = '@keyframes fadeInToast { from { opacity:0; transform:translateX(-50%) translateY(-10px); } to { opacity:1; transform:translateX(-50%) translateY(0); } }';
        document.head.appendChild(style);
    }
    
    setTimeout(() => {
        if (toast.parentNode) toast.remove();
    }, 3500);
}

function showHeatmapPopup(layerName, latlng) {
    const map = getMapObject();
    if (!map) return;

    // Ищем данные объекта — берём из последнего рендера
    const objects = window._heatmapByObject || {};
    let objData = objects[layerName];
    if (!objData) {
        const norm = typeof normalizeDistrictName === 'function' ? normalizeDistrictName(layerName) : layerName.toLowerCase();
        const simple = layerName.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
        for (const [key, val] of Object.entries(objects)) {
            const kNorm = typeof normalizeDistrictName === 'function' ? normalizeDistrictName(key) : key.toLowerCase();
            const kSimple = key.toLowerCase().replace(/[^a-zа-яё0-9]/gi, '');
            if (kNorm === norm || kSimple === simple || kSimple.includes(simple) || simple.includes(kSimple)) {
                objData = val;
                break;
            }
        }
    }

    let content = '';
    if (objData) {
        const acc = objData.accuracy || 0;
        const color = acc >= 85 ? '#10B981' : acc >= 50 ? '#F59E0B' : '#EF4444';
        content = `
            <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;min-width:180px;">
                <div style="font-size:13px;font-weight:800;color:#0F172A;margin-bottom:6px;">${escapeHtml(layerName)}</div>
                <div style="font-size:24px;font-weight:800;color:${color};margin-bottom:2px;">${acc}%</div>
                <div style="font-size:11px;color:#64748B;">точность</div>
                <div style="margin-top:8px;padding-top:8px;border-top:1px solid #E2E8F0;font-size:11px;color:#475569;">
                    Ошибок: <b>${objData.errors || 0}</b> • Попыток: <b>${objData.total_attempts || 0}</b>
                </div>
            </div>
        `;
    } else {
        content = `
            <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;min-width:160px;">
                <div style="font-size:13px;font-weight:800;color:#0F172A;margin-bottom:4px;">${escapeHtml(layerName)}</div>
                <div style="font-size:11.5px;color:#64748B;">Не встречался в ваших тестах</div>
            </div>
        `;
    }

    L.popup({ closeButton: true, maxWidth: 220 })
        .setLatLng(latlng)
        .setContent(content)
        .openOn(map);
}

window.openStudentProfileModal = openStudentProfileModal;
window.openStudentDashboardModal = openStudentProfileModal;
window.closeStudentProfileModal = closeStudentProfileModal;
window.closeStudentDashboardModal = closeStudentProfileModal;
window.unlockAchievement = unlockAchievement;
window.openWeaknessHeatmapModal = openWeaknessHeatmapModal;
window.startHeatmapMode = startHeatmapMode;
window.exitHeatmapMode = exitHeatmapMode;
window.showHeatmapPopup = showHeatmapPopup;

// Offline sync and storage
function showNetworkNotificationToast(type, message) {
    let container = document.getElementById('geoatlas-network-toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'geoatlas-network-toast-container';
        container.style.cssText = 'position: fixed; top: 24px; left: 50%; transform: translateX(-50%); z-index: 9999999; display: flex; flex-direction: column; gap: 8px; pointer-events: none; width: max-content; max-width: 90vw;';
        document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    const bg = type === 'offline' 
        ? 'linear-gradient(135deg, #7F1D1D, #991B1B)' 
        : (type === 'warning' ? 'linear-gradient(135deg, #78350F, #92400E)' : 'linear-gradient(135deg, #064E3B, #047857)');
    const border = type === 'offline' ? '#EF4444' : (type === 'warning' ? '#F59E0B' : '#10B981');
    const color = type === 'offline' ? '#FECACA' : (type === 'warning' ? '#FEF3C7' : '#D1FAE5');

    toast.style.cssText = `
        pointer-events: auto;
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 12px 20px;
        border-radius: 12px;
        background: ${bg};
        border: 1.5px solid ${border};
        color: ${color};
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.45), 0 0 15px ${border}40;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 13.5px;
        font-weight: 600;
        transform: translateY(-20px);
        opacity: 0;
        transition: all 0.35s cubic-bezier(0.175, 0.885, 0.32, 1.275);
    `;
    toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
    container.appendChild(toast);

    requestAnimationFrame(() => {
        toast.style.opacity = '1';
        toast.style.transform = 'translateY(0)';
    });

    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateY(-20px)';
        setTimeout(() => toast.remove(), 400);
    }, 4500);
}

function getPendingResultsQueue() {
    try {
        const raw = localStorage.getItem(geoatlasScopedKey('pending_results_queue'));
        return raw ? JSON.parse(raw) : [];
    } catch(e) {
        return [];
    }
}

function geoatlasScopedKey(kind) {
    const account = getCurrentStudentInfo();
    const owner = account && Number.isInteger(Number(account.id)) && Number(account.id) > 0
        ? `user:${Number(account.id)}` : 'guest';
    return `geoatlas_${kind}_v2:${owner}`;
}

function enqueuePendingResult(payload) {
    try {
        const account = getCurrentStudentInfo();
        if (!account?.id) return;
        const ownedPayload = { ...payload, owner_id: Number(account.id) };
        const q = getPendingResultsQueue();
        if (!q.some(item => item.submission_id === payload.submission_id)) {
            q.push(ownedPayload);
            localStorage.setItem(geoatlasScopedKey('pending_results_queue'), JSON.stringify(q));
        }
    } catch(e) {}
}

function dequeuePendingResult(submissionId) {
    try {
        let q = getPendingResultsQueue();
        q = q.filter(item => item.submission_id !== submissionId);
        localStorage.setItem(geoatlasScopedKey('pending_results_queue'), JSON.stringify(q));
    } catch(e) {}
}

async function syncPendingResultsQueue() {
    if (typeof navigator !== 'undefined' && !navigator.onLine) return;
    const account = getCurrentStudentInfo();
    if (!account?.id) return;
    const queueKey = geoatlasScopedKey('pending_results_queue');
    const q = getPendingResultsQueue();
    if (!q || q.length === 0) return;

    try {
        const res = await fetch('/api/results/sync-batch', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: q })
        });
        if (res.ok) {
            const ack = await res.json();
            const accepted = new Set(ack.accepted_ids || []);
            const current = JSON.parse(localStorage.getItem(queueKey) || '[]');
            localStorage.setItem(queueKey, JSON.stringify(current.filter(item => !accepted.has(item.submission_id))));
            if (accepted.size) showNetworkNotificationToast('online', `✅ Синхронизировано результатов из офлайна: ${accepted.size}`);
        }
    } catch(e) {}
}

function saveActiveQuizDraft() {
    try {
        if (!currentQuiz || currentQuiz === 'study' || typeof isExamMode === 'undefined') return;
        const draft = {
            quizType: currentQuiz,
            isExam: isExamMode,
            examCategory: typeof examCategory !== 'undefined' ? examCategory : '',
            score: score,
            mistakes: mistakes,
            total: typeof total !== 'undefined' ? total : 0,
            currentQuestion: typeof currentQuestion !== 'undefined' ? currentQuestion : 0,
            quizDataLength: (quizData && Array.isArray(quizData)) ? quizData.length : 0,
            mistakes_log: currentSessionMistakes || [],
            sessionId: typeof currentSyncSessionId !== 'undefined' ? currentSyncSessionId : '',
            timestamp: Date.now()
        };
        localStorage.setItem(geoatlasScopedKey('active_quiz_draft'), JSON.stringify(draft));
    } catch(e) {}
}

function clearActiveQuizDraft() {
    try {
        localStorage.removeItem(geoatlasScopedKey('active_quiz_draft'));
        const promptEl = document.getElementById('geoatlas-restore-draft-prompt');
        if (promptEl) promptEl.remove();
    } catch(e) {}
}

function checkActiveQuizDraft() {
    try {
        const raw = localStorage.getItem(geoatlasScopedKey('active_quiz_draft'));
        if (!raw) return;
        const draft = JSON.parse(raw);
        // Draft valid for 2 hours and was in progress
        if (Date.now() - draft.timestamp < 7200000 && draft.currentQuestion > 0 && draft.currentQuestion < draft.quizDataLength) {
            showDraftRestorePrompt(draft);
        } else {
            clearActiveQuizDraft();
        }
    } catch(e) {}
}

function showDraftRestorePrompt(draft) {
    if (document.getElementById('geoatlas-restore-draft-prompt')) return;
    const prompt = document.createElement('div');
    prompt.id = 'geoatlas-restore-draft-prompt';
    prompt.style.cssText = `
        position: fixed;
        bottom: 25px;
        left: 25px;
        z-index: 999999;
        background: linear-gradient(135deg, #1E1B4B 0%, #0F172A 100%);
        border: 2px solid #3B82F6;
        border-radius: 16px;
        padding: 18px 22px;
        box-shadow: 0 15px 35px rgba(0, 0, 0, 0.6), 0 0 20px rgba(59, 130, 246, 0.4);
        color: #F8FAFC;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        max-width: 380px;
        display: flex;
        flex-direction: column;
        gap: 12px;
    `;
    prompt.innerHTML = `
        <div style="display: flex; align-items: center; gap: 10px;">
            <div style="font-size: 26px;">💾</div>
            <div>
                <div style="font-size: 14.5px; font-weight: 700; color: #93C5FD;">Найден сохраненный прогресс!</div>
                <div style="font-size: 12px; color: #94A3B8; margin-top: 2px;">
                    Тест: <b>${escapeHtml(draft.quizType)}</b> (вопрос ${draft.currentQuestion + 1} из ${draft.quizDataLength}, набрано: ${draft.score} б.)
                </div>
            </div>
        </div>
        <div style="display: flex; gap: 8px; justify-content: flex-end;">
            <button id="discard-draft-btn" style="background: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.15); color: #94A3B8; padding: 6px 14px; border-radius: 8px; font-size: 12px; cursor: pointer;">Сбросить</button>
            <button id="restore-draft-btn" style="background: #2563EB; border: none; color: #FFFFFF; padding: 6px 16px; border-radius: 8px; font-size: 12px; font-weight: 700; cursor: pointer;">Восстановить</button>
        </div>
    `;
    document.body.appendChild(prompt);

    document.getElementById('discard-draft-btn').onclick = () => {
        clearActiveQuizDraft();
    };

    document.getElementById('restore-draft-btn').onclick = () => {
        prompt.remove();
        score = draft.score || 0;
        mistakes = draft.mistakes || 0;
        currentQuestion = draft.currentQuestion || 0;
        currentSessionMistakes = draft.mistakes_log || [];
        showQuestion();
        showNetworkNotificationToast('online', '🔄 Прогресс успешно восстановлен!');
    };
}

// Сетевые слушатели и Service Worker
if (typeof window !== 'undefined') {
    window.addEventListener('online', () => {
        showNetworkNotificationToast('online', '🌐 Связь с сервером восстановлена! Синхронизируем данные...');
        syncPendingResultsQueue();
    });
    window.addEventListener('offline', () => {
        showNetworkNotificationToast('offline', '📡 Автономный режим: соединение с сетью потеряно. Все ответы сохраняются локально.');
    });

    if ('serviceWorker' in navigator) {
        window.addEventListener('load', () => {
            navigator.serviceWorker.register('/sw.js').catch(() => {});
        });
    }

    // Периодическая фоновая синхронизация
    setInterval(syncPendingResultsQueue, 30000);
    // Проверка черновика при загрузке
    setTimeout(checkActiveQuizDraft, 1200);
}

// Duel multiplayer (1v1)
const DUEL_MODE_LABELS = {
    center: '🎯 Райцентры (7 раундов)',
    puzzle: '🧩 Сборка пазла'
};

function normalizeClientDuelMode(rawMode) {
    const m = String(rawMode || 'center').trim().toLowerCase();
    return (m === 'puzzle' || m.includes('пазл')) ? 'puzzle' : 'center';
}

function copyDuelTextSafe(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
        return navigator.clipboard.writeText(text).catch(() => copyDuelTextFallback(text));
    }
    return Promise.resolve(copyDuelTextFallback(text));
}

function copyDuelTextFallback(text) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    ta.remove();
}

function clearDuelQueryParams() {
    if (typeof window === 'undefined' || !window.history || !window.history.replaceState) return;
    try {
        const url = new URL(window.location.href);
        ['duel', 'player', 'role', 'mode'].forEach(k => url.searchParams.delete(k));
        window.history.replaceState({}, document.title, url.pathname + url.search + url.hash);
    } catch (e) {}
}

// Централизованный переключатель транспорта дуэлей:
// false -> постоянная HTTP-синхронизация (без запросов к /ws/duel/...);
// true  -> WebSocket с автоматическим HTTP fallback.
var DUEL_WEBSOCKET_ENABLED = false;

var DuelManager = {
    WEBSOCKET_ENABLED: DUEL_WEBSOCKET_ENABLED,
    active: false,
    ws: null,
    pollTimer: null,
    roomId: null,
    playerId: null,
    role: null, // 'host' or 'join'
    mode: 'center', // 'center' or 'puzzle'
    region: 'rostov',
    roomState: null,
    myScore: 0,
    oppScore: 0,
    myProgress: 0,
    oppProgress: 0,
    total: 7,
    isWsConnected: false,
    hasFinished: false,
    _gameplayStarted: false,
    _activeRound: -1,
    _pingTimer: null,
    _reconnectTimer: null,
    _roundTimerInterval: null,
    _serverTimeOffset: 0,
    _wsTimeout: null,
    _lobbyPollInterval: null,

    initFromUrl() {
        if (typeof window === 'undefined') return;
        const params = new URLSearchParams(window.location.search);
        const duelCode = params.get('duel');
        const pId = params.get('player');
        const rRole = params.get('role');
        const urlMode = params.get('mode');
        if (urlMode) {
            this.mode = normalizeClientDuelMode(urlMode);
        }
        if (duelCode) {
            closeWelcomeModal();
            if (pId && rRole) {
                this.startDuelSession(duelCode, pId, rRole, this.mode);
            } else {
                this.openModal(duelCode);
            }
        }
    },

    openModal(prefillCode = '') {
        this.injectStyles();
        let modal = document.getElementById('geoatlas-duel-modal');
        if (!modal) {
            modal = document.createElement('div');
            modal.id = 'geoatlas-duel-modal';
            modal.style.cssText = 'position: fixed; inset: 0; background: rgba(3, 7, 18, 0.88); backdrop-filter: blur(10px); z-index: 999999; display: flex; align-items: center; justify-content: center; padding: 20px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;';
            document.body.appendChild(modal);
        }
        modal.style.display = 'flex';
        this.renderModalLobby(modal, prefillCode);
    },

    closeModal() {
        if (this._lobbyPollInterval) {
            clearInterval(this._lobbyPollInterval);
            this._lobbyPollInterval = null;
        }
        const modal = document.getElementById('geoatlas-duel-modal');
        if (modal) modal.style.display = 'none';
    },

    showLobbyError(msg) {
        const box = document.getElementById('duel-lobby-error');
        if (!box) return;
        if (!msg) {
            box.style.display = 'none';
            box.textContent = '';
            return;
        }
        box.textContent = msg;
        box.style.display = 'block';
    },

    updateLobbyModeCards(modal) {
        modal.querySelectorAll('label.duel-mode-card').forEach((card) => {
            const radio = card.querySelector('input[name="duel-mode"]');
            const checked = !!(radio && radio.checked);
            card.style.borderColor = checked ? '#2563EB' : 'rgba(255, 255, 255, 0.12)';
            card.style.background = checked ? 'rgba(37, 99, 235, 0.16)' : 'rgba(255, 255, 255, 0.03)';
            card.style.boxShadow = checked ? '0 0 0 1px rgba(37, 99, 235, 0.4)' : 'none';
        });
    },

    renderModalLobby(modal, prefillCode = '') {
        if (this._lobbyPollInterval) {
            clearInterval(this._lobbyPollInterval);
            this._lobbyPollInterval = null;
        }
        const currentReg = (typeof window.currentRegionKey !== 'undefined' && window.currentRegionKey) ? window.currentRegionKey : 'rostov';
        modal.innerHTML = `
            <div style="background: #0B1120; border: 1.5px solid rgba(255, 255, 255, 0.14); border-radius: 24px; max-width: 580px; width: 100%; padding: 28px; box-shadow: 0 25px 60px rgba(0, 0, 0, 0.85); color: #F8FAFC;">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px;">
                    <div style="display: flex; align-items: center; gap: 14px;">
                        <div style="width: 52px; height: 52px; border-radius: 14px; background: linear-gradient(135deg, #EF4444, #F59E0B); display: flex; align-items: center; justify-content: center; font-size: 28px; box-shadow: 0 0 20px rgba(239, 68, 68, 0.4);">⚔️</div>
                        <div>
                            <h3 style="margin: 0; font-size: 21px; font-weight: 800; color: #FFFFFF; letter-spacing: -0.3px;">PvP-Дуэль 1 на 1</h3>
                            <div style="font-size: 12.5px; color: #94A3B8; margin-top: 3px;">Битва географов в реальном времени</div>
                        </div>
                    </div>
                    <button onclick="DuelManager.closeModal()" style="background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.1); color: #94A3B8; font-size: 22px; width: 34px; height: 34px; border-radius: 8px; cursor: pointer;">&times;</button>
                </div>

                <div style="display: flex; gap: 8px; margin-bottom: 18px; background: rgba(255, 255, 255, 0.04); padding: 4px; border-radius: 12px; border: 1px solid rgba(255, 255, 255, 0.08);">
                    <button id="duel-tab-create" style="flex: 1; padding: 10px; border-radius: 9px; font-size: 13.5px; font-weight: 700; cursor: pointer; border: none; background: #2563EB; color: #FFFFFF; transition: all 0.2s;">👑 Создать дуэль</button>
                    <button id="duel-tab-join" style="flex: 1; padding: 10px; border-radius: 9px; font-size: 13.5px; font-weight: 600; cursor: pointer; border: none; background: transparent; color: #94A3B8; transition: all 0.2s;">🔗 Войти по коду</button>
                </div>

                <div id="duel-lobby-error" style="display: none; background: rgba(239, 68, 68, 0.14); border: 1px solid rgba(239, 68, 68, 0.45); color: #FCA5A5; border-radius: 10px; padding: 10px 14px; font-size: 13px; margin-bottom: 16px;"></div>

                <!-- БЛОК СОЗДАНИЯ -->
                <div id="duel-content-create">
                    <div style="margin-bottom: 16px;">
                        <label style="display: block; font-size: 12.5px; font-weight: 700; color: #CBD5E1; margin-bottom: 8px;">Дисциплина дуэли:</label>
                        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
                            <label class="duel-mode-card" style="display: flex; align-items: center; gap: 10px; background: rgba(37, 99, 235, 0.16); border: 1.5px solid #2563EB; border-radius: 12px; padding: 12px; cursor: pointer; transition: all 0.15s;">
                                <input type="radio" name="duel-mode" value="center" checked style="accent-color: #2563EB;">
                                <div>
                                    <div style="font-size: 13px; font-weight: 700; color: #FFFFFF;">🎯 Райцентры</div>
                                    <div style="font-size: 11px; color: #94A3B8;">Скорость и точность клика (7 раундов)</div>
                                </div>
                            </label>
                            <label class="duel-mode-card" style="display: flex; align-items: center; gap: 10px; background: rgba(255, 255, 255, 0.03); border: 1.5px solid rgba(255, 255, 255, 0.12); border-radius: 12px; padding: 12px; cursor: pointer; transition: all 0.15s;">
                                <input type="radio" name="duel-mode" value="puzzle" style="accent-color: #2563EB;">
                                <div>
                                    <div style="font-size: 13px; font-weight: 700; color: #FFFFFF;">🧩 Сборка пазла</div>
                                    <div style="font-size: 11px; color: #94A3B8;">Кто быстрее соберет регион</div>
                                </div>
                            </label>
                        </div>
                    </div>

                    <div style="margin-bottom: 20px;">
                        <label style="display: block; font-size: 12.5px; font-weight: 700; color: #CBD5E1; margin-bottom: 8px;">Регион карты:</label>
                        <select id="duel-region-select" style="width: 100%; background: #0F172A; border: 1px solid rgba(255, 255, 255, 0.15); border-radius: 10px; padding: 11px 14px; color: #FFFFFF; font-size: 13.5px; outline: none;">
                            <option value="rostov" ${currentReg === 'rostov' ? 'selected' : ''}>🌾 Ростовская область</option>
                            <option value="krasnodar" ${currentReg === 'krasnodar' ? 'selected' : ''}>🌻 Краснодарский край (Кубань)</option>
                            ${(window.GEOATLAS_FEATURES && window.GEOATLAS_FEATURES.russia_map_enabled) ? `<option value="russia" ${currentReg === 'russia' ? 'selected' : ''}>🇷🇺 Российская Федерация (Субъекты)</option>` : ''}
                        </select>
                    </div>

                    <div id="duel-create-action-area">
                        <button id="btn-create-duel-room" style="width: 100%; padding: 13px; background: linear-gradient(135deg, #2563EB, #1D4ED8); border: none; border-radius: 12px; color: #FFFFFF; font-size: 14.5px; font-weight: 700; cursor: pointer; box-shadow: 0 4px 16px rgba(37, 99, 235, 0.35);">
                            🚀 Создать комнату дуэли
                        </button>
                    </div>
                </div>

                <!-- БЛОК ВХОДА ПО КОДУ -->
                <div id="duel-content-join" style="display: none;">
                    <div style="margin-bottom: 20px;">
                        <label style="display: block; font-size: 12.5px; font-weight: 700; color: #CBD5E1; margin-bottom: 8px;">Код комнаты (от соперника):</label>
                        <input type="text" id="duel-join-code-input" value="${escapeHtml(prefillCode)}" placeholder="Например: DUEL-4821" style="width: 100%; background: #0F172A; border: 1.5px solid rgba(255, 255, 255, 0.2); border-radius: 12px; padding: 13px 16px; color: #FFFFFF; font-size: 16px; font-weight: 700; text-transform: uppercase; letter-spacing: 1.5px; outline: none; box-sizing: border-box;">
                    </div>
                    <button id="btn-join-duel-room" style="width: 100%; padding: 13px; background: linear-gradient(135deg, #10B981, #059669); border: none; border-radius: 12px; color: #FFFFFF; font-size: 14.5px; font-weight: 700; cursor: pointer; box-shadow: 0 4px 16px rgba(16, 185, 129, 0.35);">
                        ⚔️ Присоединиться к битве
                    </button>
                </div>
            </div>
        `;

        modal.querySelectorAll('input[name="duel-mode"]').forEach((r) => {
            r.addEventListener('change', () => this.updateLobbyModeCards(modal));
        });
        this.updateLobbyModeCards(modal);

        const tabCreate = document.getElementById('duel-tab-create');
        const tabJoin = document.getElementById('duel-tab-join');
        const contentCreate = document.getElementById('duel-content-create');
        const contentJoin = document.getElementById('duel-content-join');

        tabCreate.onclick = () => {
            this.showLobbyError('');
            tabCreate.style.background = '#2563EB'; tabCreate.style.color = '#FFFFFF';
            tabJoin.style.background = 'transparent'; tabJoin.style.color = '#94A3B8';
            contentCreate.style.display = 'block'; contentJoin.style.display = 'none';
        };

        tabJoin.onclick = () => {
            this.showLobbyError('');
            tabJoin.style.background = '#2563EB'; tabJoin.style.color = '#FFFFFF';
            tabCreate.style.background = 'transparent'; tabCreate.style.color = '#94A3B8';
            contentCreate.style.display = 'none'; contentJoin.style.display = 'block';
        };

        if (prefillCode) {
            tabJoin.click();
        }

        document.getElementById('btn-create-duel-room').onclick = async () => {
            this.showLobbyError('');
            const btn = document.getElementById('btn-create-duel-room');
            btn.disabled = true;
            btn.textContent = '⏳ Создаём комнату...';
            try {
                const checked = modal.querySelector('input[name="duel-mode"]:checked');
                const mode = checked ? checked.value : 'center';
                const region = document.getElementById('duel-region-select').value;
                const res = await this.createRoom(mode, region);
                this.renderRoomWaitingScreen(modal, res, 'host');
            } catch (e) {
                this.showLobbyError(e.message || 'Не удалось создать комнату дуэли');
                btn.disabled = false;
                btn.textContent = '🚀 Создать комнату дуэли';
            }
        };

        document.getElementById('btn-join-duel-room').onclick = async () => {
            this.showLobbyError('');
            const codeInput = document.getElementById('duel-join-code-input');
            const code = codeInput.value.trim().toUpperCase();
            if (!code) {
                this.showLobbyError('Введите код комнаты (например, DUEL-4821)');
                return;
            }
            const btn = document.getElementById('btn-join-duel-room');
            btn.disabled = true;
            btn.textContent = '⏳ Подключаемся к комнате...';
            try {
                const res = await this.joinRoom(code);
                this.launchDuelOnMap(res);
            } catch (e) {
                this.showLobbyError(e.message || 'Ошибка входа в комнату');
                btn.disabled = false;
                btn.textContent = '⚔️ Присоединиться к битве';
            }
        };
    },

    async createRoom(mode, region) {
        const student = getCurrentStudentInfo() || {};
        const res = await fetch('/api/duel/create', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                mode: normalizeClientDuelMode(mode),
                region: region || 'rostov',
                host_name: student.name || 'Создатель',
                host_group: student.group || '-',
                host_email: student.email || ''
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || 'Ошибка создания комнаты');
        return data;
    },

    async joinRoom(roomCode) {
        const student = getCurrentStudentInfo() || {};
        const cleanName = (student.name && student.name !== 'Студент') ? student.name : 'Соперник';
        const res = await fetch('/api/duel/join', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                room_id: roomCode.trim().toUpperCase(),
                player_name: cleanName,
                player_group: student.group || '-',
                player_email: student.email || ''
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(data.detail || 'Комната не найдена, заполнена или уже завершена');
        }
        return data;
    },

    renderRoomWaitingScreen(modal, data, role) {
        if (this._lobbyPollInterval) clearInterval(this._lobbyPollInterval);
        const room = data.room || {};
        const players = room.players || [];
        const inviteUrl = `${window.location.origin}/map/${data.region}?duel=${encodeURIComponent(data.room_id)}`;
        const modeTitle = DUEL_MODE_LABELS[data.mode] || DUEL_MODE_LABELS.center;
        const regionTitle = typeof getRegionName === 'function' ? getRegionName(data.region) : data.region;

        modal.innerHTML = `
            <div style="background: #0B1120; border: 1.5px solid rgba(59, 130, 246, 0.45); border-radius: 24px; max-width: 580px; width: 100%; padding: 28px; box-shadow: 0 25px 60px rgba(0, 0, 0, 0.85); color: #F8FAFC;">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px;">
                    <div>
                        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 1.4px; color: #34D399; font-weight: 800;">✅ ГОТОВО К ПОДКЛЮЧЕНИЮ</div>
                        <h3 style="margin: 4px 0 0 0; font-size: 22px; font-weight: 800; color: #FFFFFF;">Комната создана</h3>
                    </div>
                    <button id="duel-wait-close-x" style="background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.12); color: #94A3B8; font-size: 20px; width: 34px; height: 34px; border-radius: 8px; cursor: pointer;" title="Отменить ожидание">&times;</button>
                </div>

                <div style="background: rgba(15, 23, 42, 0.9); border: 1.5px solid rgba(245, 158, 11, 0.45); border-radius: 16px; padding: 18px; text-align: center; margin-bottom: 16px;">
                    <div style="font-size: 11.5px; color: #CBD5E1; font-weight: 600; margin-bottom: 6px;">Код комнаты для второго игрока:</div>
                    <div id="duel-lobby-room-code" style="font-size: 38px; font-weight: 900; color: #FBBF24; letter-spacing: 4px; font-family: 'JetBrains Mono', monospace; user-select: all;">${escapeHtml(data.room_id)}</div>
                    <div style="display: flex; gap: 8px; justify-content: center; margin-top: 12px; flex-wrap: wrap;">
                        <button id="copy-duel-code-btn" type="button" style="background: #2563EB; border: none; border-radius: 10px; color: #FFFFFF; padding: 9px 18px; font-size: 13px; font-weight: 700; cursor: pointer;">📋 Скопировать код</button>
                        <button id="copy-duel-link-btn" type="button" style="background: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 10px; color: #E2E8F0; padding: 9px 14px; font-size: 12.5px; font-weight: 600; cursor: pointer;">🔗 Скопировать ссылку</button>
                    </div>
                    <div id="duel-copy-feedback" style="min-height: 18px; font-size: 12px; font-weight: 700; color: #34D399; margin-top: 8px;"></div>
                </div>

                <div style="display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 16px;">
                    <div style="flex: 1; min-width: 180px; background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 12px; padding: 10px 12px;">
                        <div style="font-size: 11px; color: #94A3B8;">Режим дуэли</div>
                        <div style="font-size: 13.5px; font-weight: 700; color: #FFFFFF; margin-top: 2px;">${escapeHtml(modeTitle)}</div>
                    </div>
                    <div style="flex: 1; min-width: 180px; background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 12px; padding: 10px 12px;">
                        <div style="font-size: 11px; color: #94A3B8;">Регион</div>
                        <div style="font-size: 13.5px; font-weight: 700; color: #FFFFFF; margin-top: 2px;">${escapeHtml(regionTitle)}</div>
                    </div>
                </div>

                <!-- СПИСОК УЧАСТНИКОВ -->
                <div style="margin-bottom: 20px;">
                    <div style="font-size: 12.5px; font-weight: 700; color: #CBD5E1; margin-bottom: 10px;">Участники дуэли:</div>
                    <div id="duel-lobby-players-list" style="display: flex; flex-direction: column; gap: 8px;">
                        <div style="display: flex; align-items: center; justify-content: space-between; background: rgba(16, 185, 129, 0.08); border: 1px solid rgba(16, 185, 129, 0.3); border-radius: 10px; padding: 10px 14px;">
                            <div style="display: flex; align-items: center; gap: 10px;">
                                <span>👑</span>
                                <span style="font-size: 13.5px; font-weight: 700; color: #FFFFFF;">${escapeHtml(players[0]?.name || 'Игрок 1')}</span>
                            </div>
                            <span style="font-size: 11px; color: #34D399; font-weight: 700;">В КОМНАТЕ</span>
                        </div>
                        <div id="duel-opp-slot" style="display: flex; align-items: center; justify-content: space-between; background: rgba(245, 158, 11, 0.08); border: 1px dashed rgba(245, 158, 11, 0.4); border-radius: 10px; padding: 10px 14px;">
                            <div style="display: flex; align-items: center; gap: 10px;">
                                <span>⏳</span>
                                <span style="font-size: 13px; color: #E2E8F0;">Ожидание второго игрока...</span>
                            </div>
                            <span style="font-size: 11px; color: #F59E0B; font-weight: 700;">ЖДЁМ ПОДКЛЮЧЕНИЯ</span>
                        </div>
                    </div>
                </div>

                <div style="display: flex; gap: 10px;">
                    <button id="cancel-duel-lobby-btn" style="flex: 1; padding: 12px; background: rgba(239, 68, 68, 0.14); border: 1px solid rgba(239, 68, 68, 0.45); border-radius: 12px; color: #FCA5A5; font-size: 13.5px; font-weight: 700; cursor: pointer;">Отменить</button>
                    <button id="btn-start-duel-now" style="flex: 1.6; padding: 12px; background: linear-gradient(135deg, #2563EB, #1D4ED8); border: none; border-radius: 12px; color: #FFFFFF; font-size: 14px; font-weight: 800; cursor: pointer;">
                        🗺️ Перейти на карту ожидания
                    </button>
                </div>
            </div>
        `;

        const feedbackEl = document.getElementById('duel-copy-feedback');
        document.getElementById('copy-duel-code-btn').onclick = () => {
            copyDuelTextSafe(data.room_id).then(() => {
                if (feedbackEl) {
                    feedbackEl.textContent = `✅ Код ${data.room_id} скопирован!`;
                    setTimeout(() => { if (feedbackEl) feedbackEl.textContent = ''; }, 2500);
                }
            });
        };
        document.getElementById('copy-duel-link-btn').onclick = () => {
            copyDuelTextSafe(inviteUrl).then(() => {
                if (feedbackEl) {
                    feedbackEl.textContent = '✅ Ссылка-приглашение скопирована!';
                    setTimeout(() => { if (feedbackEl) feedbackEl.textContent = ''; }, 2500);
                }
            });
        };

        const cancelLobby = async () => {
            if (this._lobbyPollInterval) {
                clearInterval(this._lobbyPollInterval);
                this._lobbyPollInterval = null;
            }
            try {
                await fetch(`/api/duel/action/${data.room_id}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ player_id: data.player_id, action: 'cancel', payload: {} })
                });
            } catch (e) {}
            this.closeModal();
        };

        document.getElementById('cancel-duel-lobby-btn').onclick = cancelLobby;
        document.getElementById('duel-wait-close-x').onclick = cancelLobby;
        document.getElementById('btn-start-duel-now').onclick = () => {
            this.launchDuelOnMap(data);
        };

        const lobbyPollInterval = setInterval(async () => {
            try {
                const res = await fetch(`/api/duel/state/${data.room_id}?player_id=${encodeURIComponent(data.player_id)}`);
                if (!res.ok) return;
                const state = await res.json();
                const currentRoom = state.room || {};
                const curPlayers = currentRoom.players || [];
                if (curPlayers.length >= 2) {
                    const opp = curPlayers.find(p => p.player_id !== data.player_id) || curPlayers[1];
                    const oppSlot = document.getElementById('duel-opp-slot');
                    if (oppSlot) {
                        oppSlot.style.background = 'rgba(16, 185, 129, 0.12)';
                        oppSlot.style.border = '1px solid rgba(16, 185, 129, 0.45)';
                        oppSlot.innerHTML = `
                            <div style="display: flex; align-items: center; gap: 10px;">
                                <span>⚔️</span>
                                <span style="font-size: 13.5px; font-weight: 700; color: #FFFFFF;">${escapeHtml(opp.name)} (${escapeHtml(opp.group || '-')})</span>
                            </div>
                            <span style="font-size: 11px; color: #34D399; font-weight: 700;">ПОДКЛЮЧЁН! 🚀</span>
                        `;
                    }
                    clearInterval(lobbyPollInterval);
                    this._lobbyPollInterval = null;
                    setTimeout(() => this.launchDuelOnMap(data), 350);
                } else if (currentRoom.status === 'cancelled') {
                    clearInterval(lobbyPollInterval);
                    this._lobbyPollInterval = null;
                    this.closeModal();
                }
            } catch (e) {}
        }, 1000);

        this._lobbyPollInterval = lobbyPollInterval;
    },

    launchDuelOnMap(data) {
        if (this._lobbyPollInterval) {
            clearInterval(this._lobbyPollInterval);
            this._lobbyPollInterval = null;
        }
        this.closeModal();

        const targetRegion = data.region || 'rostov';
        const currentReg = (typeof window.currentRegionKey !== 'undefined' && window.currentRegionKey)
            ? resolveRegionKey(window.currentRegionKey)
            : resolveRegionKey(window.location.pathname);

        if (currentReg === resolveRegionKey(targetRegion)) {
            if (window.history && window.history.replaceState) {
                const url = new URL(window.location.href);
                url.searchParams.set('duel', data.room_id);
                url.searchParams.set('player', data.player_id);
                url.searchParams.set('role', data.role);
                url.searchParams.set('mode', data.mode || 'center');
                window.history.replaceState({}, document.title, url.pathname + url.search);
            }
            this.startDuelSession(data.room_id, data.player_id, data.role, data.mode);
        } else {
            window.location.href = data.map_url || `/map/${targetRegion}?duel=${encodeURIComponent(data.room_id)}&player=${encodeURIComponent(data.player_id)}&role=${encodeURIComponent(data.role)}&mode=${encodeURIComponent(data.mode || 'center')}`;
        }
    },

    startDuelSession(roomId, playerId, role, initialMode = null) {
        this.clearAllTimers();
        this.active = true;
        this.roomId = roomId.toUpperCase();
        this.playerId = playerId;
        this.role = role;
        if (initialMode) {
            this.mode = normalizeClientDuelMode(initialMode);
        }
        this.region = (typeof window.currentRegionKey !== 'undefined' && window.currentRegionKey) ? window.currentRegionKey : 'rostov';
        this.myScore = 0;
        this.oppScore = 0;
        this.myProgress = 0;
        this.oppProgress = 0;
        this.total = this.mode === 'puzzle' ? Math.max(1, (getPuzzleData().length || 26) - 1) : 7;
        this.hasFinished = false;
        this._gameplayStarted = false;
        this._activeRound = -1;
        this.isWsConnected = false;
        this._pollingActive = false;
        this._pollInFlight = false;
        this._readySent = false;
        this._connState = (DUEL_WEBSOCKET_ENABLED && this.WEBSOCKET_ENABLED) ? 'connecting' : 'polling';
        this._wsFailures = 0;
        this._httpFailures = 0;
        this._httpConfirmed = false;
        this._maxWsRetries = 4;

        closeWelcomeModal();
        this.injectStyles();
        this.renderLiveHUD();
        this.showWaitingOverlay();
        this.connectWebSocket();
    },

    clearAllTimers() {
        this._pollingActive = false;
        this._pollInFlight = false;
        if (this._wsTimeout) { clearTimeout(this._wsTimeout); this._wsTimeout = null; }
        if (this._reconnectTimer) { clearTimeout(this._reconnectTimer); this._reconnectTimer = null; }
        if (this._pingTimer) { clearInterval(this._pingTimer); this._pingTimer = null; }
        if (this.pollTimer) { clearTimeout(this.pollTimer); clearInterval(this.pollTimer); this.pollTimer = null; }
        if (this._roundTimerInterval) { clearInterval(this._roundTimerInterval); this._roundTimerInterval = null; }
        if (this._lobbyPollInterval) { clearInterval(this._lobbyPollInterval); this._lobbyPollInterval = null; }
        if (window._centerNextQuestionTimer) { clearTimeout(window._centerNextQuestionTimer); window._centerNextQuestionTimer = null; }
    },

    fetchRoomState: async function() {
        try {
            const res = await fetch(`/api/duel/state/${this.roomId}?player_id=${encodeURIComponent(this.playerId)}`, { cache: 'no-store' });
            if (res.status === 404) {
                this._httpFailures += 1;
                this.showDuelToast('error', 'Комната дуэли не найдена или истекла');
                return null;
            }
            if (res.ok) {
                const data = await res.json();
                this._httpFailures = 0;
                this._httpConfirmed = true;
                if (!this.isWsConnected && this.active && !this.hasFinished) {
                    this.updateConnectionBadge('polling');
                }
                if (data && data.room) {
                    this.updateFromRoomState(data.room);
                    return data.room;
                }
            } else {
                this._httpFailures += 1;
            }
        } catch (e) {
            this._httpFailures += 1;
        }
        if (!this.isWsConnected && this._httpFailures >= 3 && this.active && !this.hasFinished) {
            this.updateConnectionBadge('lost');
        }
        return null;
    },

    showWaitingOverlay: function() {
        if (this.hasFinished) return;
        hideMapLoader(true);
        let el = document.getElementById('duel-waiting-overlay');
        if (!el) {
            el = document.createElement('div');
            el.id = 'duel-waiting-overlay';
            el.style.cssText = 'position:fixed;inset:0;background:rgba(3,7,18,0.86);backdrop-filter:blur(8px);z-index:9999998;display:flex;align-items:center;justify-content:center;padding:16px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;';
            document.body.appendChild(el);
        }
        el.style.display = 'flex';
        const room = this.roomState || {};
        const players = room.players || [];
        const hasOpp = players.length >= 2;
        const opp = players.find(p => p.player_id !== this.playerId);
        const modeTitle = DUEL_MODE_LABELS[this.mode] || DUEL_MODE_LABELS.center;
        const regionTitle = typeof getRegionName === 'function' ? getRegionName(this.region) : this.region;
        const inviteUrl = `${window.location.origin}/map/${this.region}?duel=${encodeURIComponent(this.roomId)}`;
        const wsBadge = this.isWsConnected
            ? '<span style="color:#34D399;">🟢 WebSocket подключён</span>'
            : '<span style="color:#FBBF24;">🟡 Работа через HTTP-синхронизацию</span>';

        el.innerHTML = `
            <div style="background:#0B1120;border:2px solid rgba(59,130,246,0.65);border-radius:22px;padding:28px;text-align:center;max-width:480px;width:100%;color:#F8FAFC;box-shadow:0 25px 60px rgba(0,0,0,0.85);">
                <div style="font-size:11px;text-transform:uppercase;letter-spacing:1.4px;color:#34D399;font-weight:800;">
                    ${hasOpp ? '✅ Оба игрока в комнате' : 'Комната создана'}
                </div>
                <h2 style="color:#FFFFFF;margin:6px 0 12px 0;font-size:21px;">
                    ${hasOpp ? 'Подготовка к старту...' : 'Ожидание второго игрока'}
                </h2>

                <div style="background:rgba(15,23,42,0.92);border:1.5px solid rgba(245,158,11,0.5);border-radius:14px;padding:14px;margin-bottom:14px;">
                    <div style="font-size:11.5px;color:#94A3B8;margin-bottom:4px;">Код комнаты для соперника:</div>
                    <div id="duel-waiting-room-code" style="font-size:34px;font-weight:900;color:#FBBF24;letter-spacing:3px;font-family:'JetBrains Mono',monospace;user-select:all;">${escapeHtml(this.roomId || '')}</div>
                    <div style="display:flex;gap:8px;justify-content:center;margin-top:10px;flex-wrap:wrap;">
                        <button id="duel-overlay-copy-code" type="button" style="background:#2563EB;color:#FFFFFF;border:none;border-radius:9px;padding:8px 16px;font-size:12.5px;font-weight:700;cursor:pointer;">📋 Скопировать код</button>
                        <button id="duel-overlay-copy-link" type="button" style="background:rgba(255,255,255,0.08);color:#E2E8F0;border:1px solid rgba(255,255,255,0.16);border-radius:9px;padding:8px 12px;font-size:12px;font-weight:600;cursor:pointer;">🔗 Ссылка</button>
                    </div>
                    <div id="duel-overlay-copy-feedback" style="min-height:16px;font-size:11.5px;font-weight:700;color:#34D399;margin-top:6px;"></div>
                </div>

                <div style="display:flex;justify-content:center;gap:8px;flex-wrap:wrap;margin-bottom:12px;font-size:12px;">
                    <span style="background:rgba(37,99,235,0.16);border:1px solid rgba(37,99,235,0.4);color:#93C5FD;padding:5px 10px;border-radius:8px;font-weight:700;">${escapeHtml(modeTitle)}</span>
                    <span style="background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.14);color:#E2E8F0;padding:5px 10px;border-radius:8px;font-weight:600;">🌍 ${escapeHtml(regionTitle)}</span>
                </div>

                <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:10px 12px;margin-bottom:16px;font-size:12.5px;">
                    ${hasOpp
                        ? `<div style="color:#34D399;font-weight:700;">⚔️ Соперник подключён: ${escapeHtml(opp?.name || 'Игрок 2')}</div>`
                        : '<div style="color:#CBD5E1;">⏳ Передайте код второму игроку — игра начнётся сразу после подключения.</div>'}
                    <div style="font-size:11.5px;margin-top:4px;">${wsBadge}</div>
                </div>

                <div id="duel-waiting-error" style="display:none;background:rgba(239,68,68,0.15);border:1px solid #EF4444;color:#FCA5A5;border-radius:10px;padding:8px 12px;font-size:12px;margin-bottom:12px;"></div>

                <button id="duel-waiting-cancel-btn" type="button" style="background:rgba(239,68,68,0.16);color:#FCA5A5;border:1px solid rgba(239,68,68,0.5);border-radius:10px;padding:10px 22px;font-size:13.5px;font-weight:700;cursor:pointer;">
                    ${hasOpp ? '🏳️ Сдаться и завершить' : '❌ Отменить комнату'}
                </button>
            </div>
        `;

        const feedbackEl = document.getElementById('duel-overlay-copy-feedback');
        document.getElementById('duel-overlay-copy-code').onclick = () => {
            copyDuelTextSafe(this.roomId).then(() => {
                if (feedbackEl) {
                    feedbackEl.textContent = `✅ Код ${this.roomId} скопирован!`;
                    setTimeout(() => { if (feedbackEl) feedbackEl.textContent = ''; }, 2500);
                }
            });
        };
        document.getElementById('duel-overlay-copy-link').onclick = () => {
            copyDuelTextSafe(inviteUrl).then(() => {
                if (feedbackEl) {
                    feedbackEl.textContent = '✅ Ссылка-приглашение скопирована!';
                    setTimeout(() => { if (feedbackEl) feedbackEl.textContent = ''; }, 2500);
                }
            });
        };
        document.getElementById('duel-waiting-cancel-btn').onclick = () => {
            if (!hasOpp && this.role === 'host') {
                this.cancelWaitingRoom();
            } else {
                this.surrenderDuel();
            }
        };
    },

    hideWaitingOverlay: function() {
        const el = document.getElementById('duel-waiting-overlay');
        if (el) el.style.display = 'none';
    },

    async cancelWaitingRoom() {
        const rid = this.roomId;
        const pid = this.playerId;
        this.clearAllTimers();
        this.hasFinished = true;
        this.active = false;
        this.hideWaitingOverlay();
        this.removeCountdownOverlay();
        const hud = document.getElementById('geoatlas-duel-live-hud');
        if (hud) hud.remove();
        clearDuelQueryParams();

        try {
            if (this.ws && this.ws.readyState === WebSocket.OPEN) {
                this.ws.send(JSON.stringify({ type: 'cancel' }));
                this.ws.close(1000, 'cancelled');
            } else if (rid && pid) {
                await fetch(`/api/duel/action/${rid}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ player_id: pid, action: 'cancel', payload: {} })
                });
            }
        } catch (e) {}
        this.showDuelToast('info', 'Комната ожидания отменена');
    },

    surrenderDuel: function() {
        if (this.hasFinished) return;
        const players = (this.roomState && this.roomState.players) || [];
        if (players.length < 2 && this.role === 'host' && (!this.roomState || this.roomState.status === 'waiting')) {
            this.cancelWaitingRoom();
            return;
        }
        this.openSurrenderConfirmModal();
    },

    openSurrenderConfirmModal() {
        if (document.getElementById('duel-surrender-confirm-modal')) return;
        const confirmModal = document.createElement('div');
        confirmModal.id = 'duel-surrender-confirm-modal';
        confirmModal.style.cssText = 'position:fixed;inset:0;background:rgba(3,7,18,0.8);backdrop-filter:blur(6px);z-index:99999998;display:flex;align-items:center;justify-content:center;padding:20px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;';
        confirmModal.innerHTML = `
            <div style="background:#0B1120;border:1.5px solid rgba(239,68,68,0.6);border-radius:20px;max-width:420px;width:100%;padding:24px;text-align:center;color:#F8FAFC;box-shadow:0 20px 50px rgba(0,0,0,0.8);">
                <div style="font-size:38px;margin-bottom:8px;">🏳️</div>
                <h3 style="margin:0 0 8px 0;font-size:19px;font-weight:800;color:#FFFFFF;">Сдаться в дуэли?</h3>
                <p style="margin:0 0 20px 0;font-size:13px;color:#94A3B8;line-height:1.5;">Вы получите техническое поражение, а после завершения откроется окно итоговых результатов.</p>
                <div style="display:flex;gap:10px;">
                    <button id="duel-cancel-surrender-btn" type="button" style="flex:1;padding:11px;background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.16);border-radius:10px;color:#E2E8F0;font-size:13px;font-weight:600;cursor:pointer;">Продолжить</button>
                    <button id="duel-confirm-surrender-btn" type="button" style="flex:1;padding:11px;background:#EF4444;border:none;border-radius:10px;color:#FFFFFF;font-size:13px;font-weight:700;cursor:pointer;">🏳️ Да, сдаться</button>
                </div>
            </div>
        `;
        document.body.appendChild(confirmModal);

        document.getElementById('duel-cancel-surrender-btn').onclick = () => confirmModal.remove();
        document.getElementById('duel-confirm-surrender-btn').onclick = () => {
            confirmModal.remove();
            this.executeSurrender();
        };
    },

    executeSurrender() {
        if (this.hasFinished) return;
        this.hideWaitingOverlay();
        this.removeCountdownOverlay();
        if (window._centerNextQuestionTimer) {
            clearTimeout(window._centerNextQuestionTimer);
            window._centerNextQuestionTimer = null;
        }
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify({ type: 'surrender' }));
            // Fallback REST check if WS reply delayed
            setTimeout(() => {
                if (!this.hasFinished) this.fetchRoomState();
            }, 800);
        } else {
            fetch(`/api/duel/action/${this.roomId}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ player_id: this.playerId, action: 'surrender', payload: {} })
            }).then(r => r.json()).then(data => {
                if (data && data.room) this.updateFromRoomState(data.room);
            }).catch(() => {
                this.showDuelToast('error', 'Не удалось отправить сдачу на сервер');
            });
        }
    },

    connectWebSocket() {
        if (this.hasFinished || !this.active) return;
        if (!DUEL_WEBSOCKET_ENABLED || !this.WEBSOCKET_ENABLED) {
            this.isWsConnected = false;
            this.updateConnectionBadge('polling');
            this.fallbackToPolling();
            return;
        }
        if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
            return;
        }
        if (this._wsTimeout) {
            clearTimeout(this._wsTimeout);
            this._wsTimeout = null;
        }
        const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        const url = `${proto}//${location.host}/ws/duel/${this.roomId}/${this.playerId}`;
        try {
            const ws = new WebSocket(url);
            this.ws = ws;
            ws.onopen = async () => {
                if (this.ws !== ws || this.hasFinished || !this.active) {
                    try { ws.close(1000, 'stale'); } catch (e) {}
                    return;
                }
                if (this._wsTimeout) { clearTimeout(this._wsTimeout); this._wsTimeout = null; }
                if (this._reconnectTimer) { clearTimeout(this._reconnectTimer); this._reconnectTimer = null; }
                if (this.pollTimer) { clearInterval(this.pollTimer); this.pollTimer = null; }

                this.isWsConnected = true;
                this._wsFailures = 0;
                this._httpFailures = 0;
                this._httpConfirmed = true;
                this.updateConnectionBadge('connected');

                if (this._pingTimer) clearInterval(this._pingTimer);
                this._pingTimer = setInterval(() => {
                    if (this.ws === ws && ws.readyState === WebSocket.OPEN) {
                        ws.send(JSON.stringify({ type: 'ping' }));
                    }
                }, 20000);

                this.sendAction({ type: 'ping' });
                const state = await this.fetchRoomState();
                if (this.ws !== ws || !state || this.hasFinished) return;

                if (state.status === 'finished') {
                    this.hideWaitingOverlay();
                    this.onGameOver(state);
                } else if (state.status === 'cancelled') {
                    this.cancelWaitingRoom();
                } else if (state.status === 'playing') {
                    this.hideWaitingOverlay();
                    if (!this._gameplayStarted) {
                        this.startGamePlay(state);
                    } else {
                        this.updateFromRoomState(state);
                    }
                } else {
                    this.showWaitingOverlay();
                    this.sendAction({ type: 'ready', ready: true });
                }
            };
            ws.onmessage = (e) => {
                if (this.ws !== ws) return;
                try {
                    const msg = JSON.parse(e.data);
                    this.handleSocketMessage(msg);
                } catch (err) {}
            };
            ws.onerror = () => {
                if (this.ws !== ws || this.hasFinished || !this.active) return;
                this.fallbackToPolling();
                if (!this._httpConfirmed || this._httpFailures > 0) {
                    this.updateConnectionBadge(this._httpFailures >= 3 ? 'lost' : 'reconnecting');
                }
            };
            ws.onclose = () => {
                if (this.ws !== ws) return;
                this.ws = null;
                this.isWsConnected = false;
                if (this._wsTimeout) { clearTimeout(this._wsTimeout); this._wsTimeout = null; }
                if (this._pingTimer) { clearInterval(this._pingTimer); this._pingTimer = null; }
                if (this.hasFinished || !this.active) {
                    return;
                }
                this._wsFailures += 1;
                this.fallbackToPolling();

                if (this._httpConfirmed && this._httpFailures === 0) {
                    this.updateConnectionBadge('polling');
                } else if (this._httpFailures >= 3) {
                    this.updateConnectionBadge('lost');
                } else {
                    this.updateConnectionBadge('reconnecting');
                }

                if (!this._reconnectTimer && this._wsFailures <= (this._maxWsRetries || 4)) {
                    const backoffMs = Math.min(15000, 2000 * Math.pow(2, Math.max(0, this._wsFailures - 1)));
                    this._reconnectTimer = setTimeout(() => {
                        this._reconnectTimer = null;
                        if (this.active && !this.hasFinished && !this.isWsConnected) {
                            this.connectWebSocket();
                        }
                    }, backoffMs);
                }
            };
        } catch (e) {
            this.fallbackToPolling();
        }
        const activeWsRef = this.ws;
        this._wsTimeout = setTimeout(() => {
            if (this.ws === activeWsRef && !this.isWsConnected && this.active && !this.hasFinished) {
                this.fallbackToPolling();
                if (this._httpConfirmed && this._httpFailures === 0) {
                    this.updateConnectionBadge('polling');
                }
            }
        }, 2200);
    },

    fallbackToPolling() {
        if (this._pollingActive || this.pollTimer || this.hasFinished || !this.active) return;
        this._pollingActive = true;
        this.updateConnectionBadge('polling');

        if (!this._readySent) {
            this._readySent = true;
            this.sendAction({ type: 'ready', ready: true });
        }

        const scheduleNextPoll = () => {
            if (!this._pollingActive || !this.active || this.hasFinished || this.isWsConnected) {
                this.pollTimer = null;
                this._pollingActive = false;
                return;
            }
            const status = this.roomState ? this.roomState.status : 'waiting';
            const playerCount = (this.roomState && Array.isArray(this.roomState.players)) ? this.roomState.players.length : 1;
            let delayMs = 1000;
            if (this._httpFailures > 0) {
                delayMs = Math.min(4000, 1000 * Math.pow(2, Math.min(2, this._httpFailures)));
            } else if (status === 'waiting' && playerCount < 2) {
                delayMs = 1500;
            }
            this.pollTimer = setTimeout(async () => {
                if (!this._pollingActive || !this.active || this.hasFinished || this.isWsConnected) {
                    this.pollTimer = null;
                    this._pollingActive = false;
                    return;
                }
                if (!this._pollInFlight) {
                    this._pollInFlight = true;
                    try {
                        await this.fetchRoomState();
                        if (this.roomState && (this.roomState.status === 'waiting' || this.roomState.status === 'ready') && !this._gameplayStarted) {
                            const me = (this.roomState.players || []).find(p => p.player_id === this.playerId);
                            if (me && !me.ready) {
                                this.sendAction({ type: 'ready', ready: true });
                            }
                        }
                    } finally {
                        this._pollInFlight = false;
                    }
                }
                scheduleNextPoll();
            }, delayMs);
        };

        scheduleNextPoll();
    },

    sendAction(actionData) {
        if (!actionData.action_id) actionData.action_id = crypto.randomUUID();
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(actionData));
        } else {
            fetch(`/api/duel/action/${this.roomId}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    player_id: this.playerId,
                    action: actionData.type || 'action',
                    payload: actionData
                })
            }).then(r => r.json()).then(data => {
                if (data && data.room) this.updateFromRoomState(data.room);
            }).catch(() => {});
        }
    },

    handleSocketMessage(msg) {
        if (!msg) return;
        if (msg.type === 'pong' && typeof msg.server_now === 'number') {
            this._serverTimeOffset = msg.server_now - (Date.now() / 1000);
            return;
        }
        if (msg.type === 'error') {
            const errEl = document.getElementById('duel-waiting-error');
            if (errEl) {
                errEl.textContent = msg.message || 'Ошибка WebSocket-соединения';
                errEl.style.display = 'block';
            }
            this.showDuelToast('error', msg.message || 'Ошибка дуэли');
            return;
        }
        if (msg.type === 'room_cancelled') {
            this.cancelWaitingRoom();
            return;
        }
        if (msg.room) {
            this.updateFromRoomState(msg.room);
        }
        if (msg.type === 'player_connected') {
            if (this.roomState && !this._gameplayStarted && this.roomState.status !== 'finished') {
                this.showWaitingOverlay();
                if (msg.player_id !== this.playerId) {
                    this.showDuelToast('success', `🟢 ${msg.player_name || 'Соперник'} подключился`);
                }
            } else if (msg.player_id !== this.playerId) {
                this.setOpponentStatusBadge('online');
                this.showDuelToast('success', `🟢 ${msg.player_name || 'Соперник'} снова в сети`);
            }
        } else if (msg.type === 'player_disconnected') {
            if (msg.player_id !== this.playerId && !this.hasFinished) {
                this.setOpponentStatusBadge('offline');
                this.showDuelToast('warning', `⚠️ ${msg.player_name || 'Соперник'} потерял соединение`);
            }
        } else if (msg.type === 'countdown') {
            this.hideWaitingOverlay();
            this.showCountdownOverlay(msg.seconds);
        } else if (msg.type === 'game_start') {
            this.hideWaitingOverlay();
            this.startGamePlay(msg.room);
        } else if (msg.type === 'round_next') {
            if (this.mode === 'center' && msg.room && !this.hasFinished) {
                if (typeof msg.timed_out_round === 'number') {
                    this.showDuelToast('warning', `⏱ Время раунда ${msg.timed_out_round + 1} вышло — переходим дальше`);
                }
                this.enterCenterRound(msg.room);
            }
        } else if (msg.type === 'opponent_action') {
            this.onOpponentAction(msg);
        } else if (msg.type === 'game_over') {
            this.hideWaitingOverlay();
            this.onGameOver(msg.room);
        }
    },

    updateFromRoomState(room) {
        if (!room) return;
        if (typeof room.server_now === 'number') {
            this._serverTimeOffset = room.server_now - (Date.now() / 1000);
        }
        const prevRound = this.roomState ? this.roomState.current_round : -1;
        this.roomState = room;
        this.mode = normalizeClientDuelMode(room.mode);
        this.region = room.region || this.region;

        const players = room.players || [];
        const myP = players.find(p => p.player_id === this.playerId);
        const oppP = players.find(p => p.player_id !== this.playerId);

        this.total = room.total_items || (myP && myP.total) || this.total || 7;
        if (myP) {
            this.myScore = myP.score;
            this.myProgress = myP.progress;
        }
        if (oppP) {
            this.oppScore = oppP.score;
            this.oppProgress = oppP.progress;
            this.setOpponentStatusBadge(oppP.online ? 'online' : 'offline');
        }

        this.updateHUDValues(myP, oppP, room);

        if (room.status === 'cancelled' && !this.hasFinished) {
            this.cancelWaitingRoom();
            return;
        }

        if ((room.status === 'waiting' || room.status === 'ready') && !this._gameplayStarted && !this.hasFinished) {
            const waitEl = document.getElementById('duel-waiting-overlay');
            if (waitEl && waitEl.style.display !== 'none') {
                this.showWaitingOverlay();
            }
        }

        if (room.status === 'playing' && !this._gameplayStarted && !this.hasFinished) {
            this.hideWaitingOverlay();
            this.startGamePlay(room);
        } else if (
            room.status === 'playing' &&
            this._gameplayStarted &&
            this.mode === 'center' &&
            typeof room.current_round === 'number' &&
            room.current_round !== this._activeRound &&
            room.current_round !== prevRound
        ) {
            this.enterCenterRound(room);
        }

        if (room.status === 'finished' && !this.hasFinished) {
            this.hideWaitingOverlay();
            this.onGameOver(room);
        }
    },

    startGamePlay(room) {
        if (!room || this.hasFinished) return;
        this.mode = normalizeClientDuelMode(room.mode);
        this.region = room.region || this.region;
        this.total = room.total_items || this.total || (this.mode === 'puzzle' ? 25 : 7);

        if (!getMapObject()) {
            setTimeout(() => {
                if (!this._gameplayStarted && !this.hasFinished) this.startGamePlay(room);
            }, 150);
            return;
        }

        this._gameplayStarted = true;
        hideMapLoader(true);
        this.removeCountdownOverlay();
        this.hideWaitingOverlay();
        closeWelcomeModal();

        // Разворачиваем панель режима, чтобы игровой интерфейс всегда был виден
        const panel = document.getElementById('quiz-controls');
        if (panel) panel.classList.remove('collapsed');
        document.body.classList.remove('ui-collapsed');

        const players = room.players || [];
        const myP = players.find(p => p.player_id === this.playerId);
        const oppP = players.find(p => p.player_id !== this.playerId);

        this.renderLiveHUD();
        this.updateHUDValues(myP, oppP, room);

        if (this.mode === 'center') {
            if (typeof isPuzzleMode !== 'undefined' && isPuzzleMode) {
                exitPuzzleMode(true);
            }
            const pm = document.getElementById('puzzle-mode');
            if (pm) pm.style.display = 'none';

            if (room.questions && room.questions.length > 0) {
                quizData = room.questions.map(q => ({
                    type: 'center',
                    correctAnswer: q.name,
                    correctLat: q.lat,
                    correctLon: q.lon,
                    hint: `Статус: ${q.status || 'райцентр'}`,
                    centerName: q.name
                }));
                totalQuestions = quizData.length;
                maxPossibleScore = totalQuestions * 3;
                score = myP ? (myP.score || 0) : 0;
                mistakes = myP ? (myP.mistakes || 0) : 0;
                const regionTitle = typeof getRegionName === 'function' ? getRegionName(this.region) : this.region;
                prepareQuizUI('center', `🎯 Дуэль: Райцентры (${regionTitle})`, false, false);
                updateScore();
                this.enterCenterRound(room);
            } else {
                startCenterQuiz();
            }
        } else if (this.mode === 'puzzle') {
            if (this._roundTimerInterval) {
                clearInterval(this._roundTimerInterval);
                this._roundTimerInterval = null;
            }
            startPuzzleMode();
            this.startSyncedRoundTimer(room);
        }
    },

    enterCenterRound(room) {
        if (!room || this.mode !== 'center' || this.hasFinished) return;
        const roundIdx = Math.max(0, Math.min((quizData.length || 1) - 1, Number(room.current_round || 0)));
        if (this._activeRound === roundIdx) return;

        if (window._centerNextQuestionTimer) {
            clearTimeout(window._centerNextQuestionTimer);
            window._centerNextQuestionTimer = null;
        }
        this._activeRound = roundIdx;
        currentQuestion = roundIdx;

        const players = room.players || [];
        const myP = players.find(p => p.player_id === this.playerId);
        const oppP = players.find(p => p.player_id !== this.playerId);
        this.updateHUDValues(myP, oppP, room);

        const answeredMap = (room.round_answers && room.round_answers[String(roundIdx)]) || {};
        const myAns = answeredMap[this.playerId];
        if (myAns) {
            showQuestion();
            if (window._clickBlocker) {
                try {
                    if (window._clickHandler) window._clickBlocker.off('click', window._clickHandler);
                    const m = getMapObject();
                    if (m) m.removeLayer(window._clickBlocker);
                } catch (e) {}
                window._clickBlocker = null;
                window._clickHandler = null;
            }
            this.showCenterRoundAnsweredState(roundIdx, myAns.points || 0, myAns.distance || 0);
        } else {
            showQuestion();
        }
        this.startSyncedRoundTimer(room);
    },

    showCenterRoundAnsweredState(roundIdx, pointsAwarded, distance) {
        const container = document.getElementById('options-container');
        if (!container) return;
        const prev = document.getElementById('duel-round-wait-box');
        if (prev) prev.remove();
        const box = document.createElement('div');
        box.id = 'duel-round-wait-box';
        box.style.cssText = 'margin-top:10px;padding:10px 12px;border-radius:10px;background:rgba(37,99,235,0.12);border:1px solid rgba(37,99,235,0.35);color:#1E3A8A;font-size:12.5px;font-weight:700;text-align:center;';
        box.textContent = `✓ Ответ по раунду ${roundIdx + 1}/${this.total} отправлен (+${pointsAwarded} б., ${Math.round(distance)} км). Ожидаем соперника...`;
        container.appendChild(box);
    },

    startSyncedRoundTimer(room) {
        if (this._roundTimerInterval) clearInterval(this._roundTimerInterval);
        const duration = Number(room.round_duration || 20);
        const startedAt = Number(room.round_started_at || (Date.now() / 1000));
        const renderTick = () => {
            const timerBadge = document.getElementById('hud-round-timer');
            if (!timerBadge || this.hasFinished) return;
            if (this.mode === 'puzzle') {
                const elapsed = Math.max(0, Math.floor((Date.now() / 1000) + this._serverTimeOffset - Number((this.roomState && this.roomState.start_time) || (Date.now() / 1000))));
                const mm = String(Math.floor(elapsed / 60)).padStart(2, '0');
                const ss = String(elapsed % 60).padStart(2, '0');
                timerBadge.textContent = `⏱ ${mm}:${ss}`;
                return;
            }
            const nowServer = (Date.now() / 1000) + this._serverTimeOffset;
            const rem = Math.max(0, Math.ceil(duration - (nowServer - startedAt)));
            timerBadge.textContent = `⏱ ${rem}с`;
            timerBadge.style.color = rem <= 5 ? '#FCA5A5' : '#93C5FD';
        };
        renderTick();
        this._roundTimerInterval = setInterval(renderTick, 500);
    },

    showCountdownOverlay(seconds) {
        let el = document.getElementById('duel-countdown-overlay');
        if (!el) {
            el = document.createElement('div');
            el.id = 'duel-countdown-overlay';
            el.style.cssText = 'position: fixed; inset: 0; background: rgba(3, 7, 18, 0.85); backdrop-filter: blur(8px); z-index: 9999999; display: flex; flex-direction: column; align-items: center; justify-content: center; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; pointer-events: none;';
            document.body.appendChild(el);
        }
        el.innerHTML = `
            <div style="font-size: 13px; font-weight: 700; color: #93C5FD; margin-bottom: 6px;">${escapeHtml(DUEL_MODE_LABELS[this.mode] || '')}</div>
            <div style="font-size: 16px; font-weight: 800; color: #F59E0B; text-transform: uppercase; letter-spacing: 2px; margin-bottom: 12px;">⚔️ Оба игрока готовы — битва через:</div>
            <div style="font-size: 110px; font-weight: 900; color: #FFFFFF; text-shadow: 0 0 35px rgba(245, 158, 11, 0.8);">${seconds}</div>
        `;
    },

    removeCountdownOverlay() {
        const el = document.getElementById('duel-countdown-overlay');
        if (el) el.remove();
    },

    renderLiveHUD() {
        let hud = document.getElementById('geoatlas-duel-live-hud');
        if (!hud) {
            hud = document.createElement('div');
            hud.id = 'geoatlas-duel-live-hud';
            document.body.appendChild(hud);
        }
        const student = getCurrentStudentInfo() || { name: 'Вы' };
        const isPuzzle = this.mode === 'puzzle';
        const initialBadge = isPuzzle ? '🧩 ГОНКА ПАЗЛА' : `🎯 РАУНД 1 / ${this.total || 7}`;
        const initialSub = `Прогресс: 0 / ${this.total || 7}`;

        hud.innerHTML = `
            <div class="duel-hud-container">
                <!-- ВЫ -->
                <div class="duel-player-box my-box">
                    <div class="duel-box-header">
                        <span class="duel-crown">👑</span>
                        <span class="duel-name" id="hud-my-name">${escapeHtml(student.name || 'Вы')}</span>
                        <span class="duel-score" id="hud-my-score">0 б.</span>
                    </div>
                    <div class="duel-bar-track">
                        <div class="duel-bar-fill my-fill" id="hud-my-bar" style="width: 0%"></div>
                    </div>
                    <div class="duel-sub-info" id="hud-my-sub">${initialSub}</div>
                </div>

                <!-- ЦЕНТР VS -->
                <div class="duel-vs-box">
                    <div class="duel-vs-title" id="hud-mode-label">${isPuzzle ? '🧩 ПАЗЛ 1V1' : '🎯 РАЙЦЕНТРЫ 1V1'}</div>
                    <div style="display:flex;gap:6px;align-items:center;">
                        <div class="duel-vs-badge" id="hud-round-badge">${initialBadge}</div>
                        <div class="duel-vs-badge" id="hud-round-timer" style="border-color:#3B82F6;background:rgba(59,130,246,0.15);color:#93C5FD;">⏱ --</div>
                    </div>
                    <div id="hud-conn-status" style="font-size:10px;color:#FBBF24;font-weight:700;">🟡 Работа через HTTP-синхронизацию</div>
                    <button onclick="DuelManager.surrenderDuel()" class="duel-surrender-btn" title="Сдаться (техническое поражение)">🏳️ Сдаться</button>
                </div>

                <!-- СОПЕРНИК -->
                <div class="duel-player-box opp-box">
                    <div class="duel-box-header">
                        <span class="duel-score opp-score" id="hud-opp-score">0 б.</span>
                        <span class="duel-name" id="hud-opp-name">Соперник</span>
                        <span class="duel-crown" id="hud-opp-net-dot" title="Статус соперника">⚔️</span>
                    </div>
                    <div class="duel-bar-track">
                        <div class="duel-bar-fill opp-fill" id="hud-opp-bar" style="width: 0%"></div>
                    </div>
                    <div class="duel-sub-info" id="hud-opp-sub">Ожидание второго игрока...</div>
                </div>
            </div>
            <div id="duel-live-event-banner" class="duel-event-banner"></div>
        `;
        this.updateConnectionBadge(this._connState || ((DUEL_WEBSOCKET_ENABLED && this.WEBSOCKET_ENABLED) ? 'connecting' : 'polling'));
    },

    updateConnectionBadge(state) {
        this._connState = state || 'connecting';
        const el = document.getElementById('hud-conn-status');
        if (!el) return;
        if (state === 'connected') {
            el.textContent = '🟢 WebSocket подключён';
            el.style.color = '#34D399';
        } else if (state === 'polling') {
            el.textContent = '🟡 Работа через HTTP-синхронизацию';
            el.style.color = '#FBBF24';
        } else if (state === 'lost') {
            el.textContent = '🔴 Соединение потеряно';
            el.style.color = '#F87171';
        } else {
            el.textContent = '🔄 Выполняется переподключение...';
            el.style.color = '#FBBF24';
        }
    },

    setOpponentStatusBadge(status) {
        const dot = document.getElementById('hud-opp-net-dot');
        if (dot) {
            dot.textContent = status === 'online' ? '🟢' : '⚠️';
            dot.title = status === 'online' ? 'Соперник в сети' : 'Соперник отключился';
        }
    },

    updateHUDValues(myP, oppP, room = null) {
        const myNameEl = document.getElementById('hud-my-name');
        const myScoreEl = document.getElementById('hud-my-score');
        const myBarEl = document.getElementById('hud-my-bar');
        const mySubEl = document.getElementById('hud-my-sub');

        const oppScoreEl = document.getElementById('hud-opp-score');
        const oppNameEl = document.getElementById('hud-opp-name');
        const oppBarEl = document.getElementById('hud-opp-bar');
        const oppSubEl = document.getElementById('hud-opp-sub');
        const roundBadgeEl = document.getElementById('hud-round-badge');
        const modeLabelEl = document.getElementById('hud-mode-label');

        const totalItems = this.total || 7;

        if (myP && myNameEl && myScoreEl && myBarEl && mySubEl) {
            myNameEl.textContent = myP.name || 'Вы';
            myScoreEl.textContent = `${myP.score} б.`;
            const pct = Math.min(100, Math.round((myP.progress / totalItems) * 100));
            myBarEl.style.width = `${pct}%`;
            mySubEl.textContent = this.mode === 'puzzle'
                ? `Собрано: ${myP.progress} / ${totalItems} • Ошибок: ${myP.mistakes || 0}`
                : `Прогресс: ${myP.progress} / ${totalItems}`;
        }

        if (oppP && oppScoreEl && oppBarEl && oppSubEl && oppNameEl) {
            oppNameEl.textContent = oppP.name || 'Соперник';
            oppScoreEl.textContent = `${oppP.score} б.`;
            const pct = Math.min(100, Math.round((oppP.progress / totalItems) * 100));
            oppBarEl.style.width = `${pct}%`;
            if (!oppP.online && !this.hasFinished) {
                oppSubEl.textContent = `⚠️ Отключился (${oppP.progress}/${totalItems})`;
            } else if (this.mode === 'puzzle') {
                oppSubEl.textContent = `Собрано: ${oppP.progress} / ${totalItems} • Ошибок: ${oppP.mistakes || 0}`;
            } else if (room && room.round_answers && typeof room.current_round === 'number') {
                const ansMap = room.round_answers[String(room.current_round)] || {};
                const oppAnsweredCur = !!ansMap[oppP.player_id];
                oppSubEl.textContent = oppAnsweredCur
                    ? `✓ Ответил в раунде ${room.current_round + 1}/${totalItems}`
                    : `Думает над раундом ${room.current_round + 1}/${totalItems}`;
            } else {
                oppSubEl.textContent = `Прогресс: ${oppP.progress} / ${totalItems}`;
            }
        }

        if (modeLabelEl) {
            modeLabelEl.textContent = this.mode === 'puzzle' ? '🧩 ПАЗЛ 1V1' : '🎯 РАЙЦЕНТРЫ 1V1';
        }

        if (roundBadgeEl) {
            if (this.mode === 'center') {
                const curRound = room && typeof room.current_round === 'number'
                    ? Math.min(totalItems, room.current_round + 1)
                    : Math.min(totalItems, (myP?.progress || 0) + 1);
                roundBadgeEl.textContent = `РАУНД ${curRound} / ${totalItems}`;
            } else {
                roundBadgeEl.textContent = `ГОНКА ПАЗЛА`;
            }
        }
    },

    submitCenterAnswer(questionIndex, points, distance, targetName, lat = null, lon = null) {
        if (!this.active || this.hasFinished) return;
        const payload = {
            type: 'answer_center',
            question_index: questionIndex,
            points: points,
            distance: distance,
            target_name: targetName
        };
        if (typeof lat === 'number' && typeof lon === 'number') {
            payload.lat = lat;
            payload.lon = lon;
        }
        this.sendAction(payload);
    },

    submitPuzzlePiece(placedCount, mistakes, districtName, districtId = null) {
        if (!this.active || this.hasFinished) return;
        this.sendAction({
            type: 'place_piece',
            district_id: districtId,
            placed_count: placedCount,
            mistakes: mistakes,
            district_name: districtName
        });
    },

    submitPuzzleMistake(mistakes, districtName = '') {
        if (!this.active || this.hasFinished) return;
        this.sendAction({
            type: 'puzzle_mistake',
            mistakes: mistakes,
            district_name: districtName
        });
    },

    showDuelToast(type, text) {
        const banner = document.getElementById('duel-live-event-banner');
        if (!banner) return;
        banner.style.borderColor = type === 'error' ? '#EF4444' : (type === 'warning' ? '#F59E0B' : (type === 'success' ? '#10B981' : '#38BDF8'));
        banner.textContent = text;
        banner.style.opacity = '1';
        banner.style.transform = 'translateY(0)';
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            banner.style.opacity = '0';
            banner.style.transform = 'translateY(-10px)';
        }, 2800);
    },

    onOpponentAction(msg) {
        if (!msg || msg.player_id === this.playerId) return;
        let text = '';
        if (msg.action === 'answer_center') {
            text = `⚡ Соперник ответил в раунде ${(msg.question_index || 0) + 1} (+${msg.points} б., ${Math.round(msg.distance || 0)} км)`;
        } else if (msg.action === 'place_piece') {
            text = `🧩 Соперник собрал «${msg.district_name || 'район'}» (${msg.placed_count}/${this.total})`;
        } else if (msg.action === 'puzzle_mistake') {
            text = `⚠️ Ошибка соперника на «${msg.district_name || 'районе'}» (ошибок: ${msg.mistakes})`;
        }
        if (text) this.showDuelToast('info', text);
    },

    teardownGameplayUiAfterMatch() {
        stopTimer();
        stopPuzzleTimer();
        if (window._clickBlocker) {
            try {
                if (window._clickHandler) window._clickBlocker.off('click', window._clickHandler);
                const m = getMapObject();
                if (m) m.removeLayer(window._clickBlocker);
            } catch (e) {}
            window._clickBlocker = null;
            window._clickHandler = null;
        }
        if (typeof removePuzzleDropZone === 'function') removePuzzleDropZone();
        if (typeof removePuzzleGhost === 'function') removePuzzleGhost();

        const qm = document.getElementById('quiz-mode');
        const pm = document.getElementById('puzzle-mode');
        const nm = document.getElementById('normal-mode');
        const rm = document.getElementById('results-mode');
        if (qm) qm.style.display = 'none';
        if (pm) pm.style.display = 'none';
        if (rm) rm.style.display = 'none';
        if (nm) nm.style.display = 'block';
    },

    onGameOver(room) {
        if (this.hasFinished) return;
        this.hasFinished = true;
        this.active = false;
        this.clearAllTimers();
        this.hideWaitingOverlay();
        this.removeCountdownOverlay();

        const confirmModal = document.getElementById('duel-surrender-confirm-modal');
        if (confirmModal) confirmModal.remove();

        // Закрываем WebSocket корректно ПОСЛЕ установки hasFinished = true
        if (this.ws) {
            try {
                if (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING) {
                    this.ws.close(1000, 'game_over');
                }
            } catch (e) {}
            this.ws = null;
        }

        const players = (room && room.players) || [];
        const myP = players.find(p => p.player_id === this.playerId) || { name: 'Вы', score: this.myScore, progress: this.myProgress, correct_answers: 0, mistakes: 0 };
        const oppP = players.find(p => p.player_id !== this.playerId) || { name: 'Соперник', score: this.oppScore, progress: this.oppProgress, correct_answers: 0, mistakes: 0 };

        this.updateHUDValues(myP, oppP, room);

        const isWinner = room && room.winner === this.playerId;
        const isDraw = room && room.winner === 'draw';

        if (isWinner && typeof unlockAchievement === 'function') {
            unlockAchievement('duel_master');
            try {
                const curBonus = parseInt(localStorage.getItem('geoatlas_duel_bonus_xp') || '0', 10);
                localStorage.setItem('geoatlas_duel_bonus_xp', String(curBonus + 50));
            } catch (e) {}
        }

        const existing = document.getElementById('duel-results-modal');
        if (existing) existing.remove();

        const modal = document.createElement('div');
        modal.id = 'duel-results-modal';
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-modal', 'true');
        modal.style.cssText = 'position: fixed; inset: 0; background: rgba(3, 7, 18, 0.92); backdrop-filter: blur(12px); z-index: 99999999; display: flex; align-items: center; justify-content: center; padding: 20px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;';

        const headerTitle = isWinner ? '🏆 ПОБЕДА В ДУЭЛИ!' : (isDraw ? '🤝 БОЕВАЯ НИЧЬЯ!' : '⚔️ ПОБЕДА СОПЕРНИКА');
        const headerColor = isWinner ? '#F59E0B' : (isDraw ? '#38BDF8' : '#F87171');
        const headerGlow = isWinner ? '0 0 30px rgba(245, 158, 11, 0.55)' : 'none';
        const isSurrender = room && room.finish_reason === 'surrender';
        const reasonBadge = isSurrender ? '🏳️ Завершено из-за сдачи игрока' : '✅ Обычное завершение матча';
        const modeTitle = DUEL_MODE_LABELS[normalizeClientDuelMode((room && room.mode) || this.mode)] || DUEL_MODE_LABELS.center;
        const regionTitle = typeof getRegionName === 'function' ? getRegionName((room && room.region) || this.region) : this.region;
        const totalTarget = (room && room.total_items) || this.total || 7;

        modal.innerHTML = `
            <div style="background: #0B1120; border: 2px solid ${headerColor}; border-radius: 24px; max-width: 580px; width: 100%; padding: 30px; box-shadow: 0 25px 60px rgba(0, 0, 0, 0.9), ${headerGlow}; color: #F8FAFC; text-align: center;">
                <div style="font-size: 52px; margin-bottom: 6px;">${isWinner ? '👑' : (isDraw ? '🤝' : '⚔️')}</div>
                <h2 id="duel-results-title" style="font-size: 27px; font-weight: 900; color: ${headerColor}; margin: 0 0 8px 0; letter-spacing: -0.5px;">${headerTitle}</h2>
                <div style="display: inline-block; padding: 4px 12px; border-radius: 999px; background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14); font-size: 12px; font-weight: 700; color: #CBD5E1; margin-bottom: 8px;">
                    ${reasonBadge}
                </div>
                <div id="duel-results-reason" style="font-size: 13.5px; color: #94A3B8; margin-bottom: 14px;">${escapeHtml((room && room.winner_reason) || '')}</div>
                <div style="font-size: 12px; color: #93C5FD; margin-bottom: 18px;">${escapeHtml(modeTitle)} • 🌍 ${escapeHtml(regionTitle)}</div>

                ${isWinner ? `
                    <div style="background: linear-gradient(135deg, rgba(245, 158, 11, 0.15), rgba(30, 41, 59, 0.8)); border: 1.5px solid #F59E0B; border-radius: 14px; padding: 12px 14px; margin-bottom: 18px; display: flex; align-items: center; gap: 12px; text-align: left;">
                        <div style="font-size: 28px;">⚔️</div>
                        <div>
                            <div style="font-size: 11px; text-transform: uppercase; color: #FBBF24; font-weight: 800;">Достижение разблокировано</div>
                            <div style="font-size: 14px; font-weight: 700; color: #FFFFFF;">Гроза дуэлей (+50 XP)</div>
                        </div>
                    </div>
                ` : ''}

                <!-- СРАВНЕНИЕ РЕЗУЛЬТАТОВ -->
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 22px;">
                    <div id="duel-res-my-card" style="background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(16, 185, 129, 0.35); border-radius: 14px; padding: 16px;">
                        <div style="font-size: 12.5px; color: #CBD5E1; font-weight: 700;">👑 ${escapeHtml(myP.name || 'Вы')}</div>
                        <div style="font-size: 32px; font-weight: 900; color: #34D399; margin: 6px 0;">${myP.score ?? 0}</div>
                        <div style="font-size: 11.5px; color: #94A3B8;">Прогресс: <b>${myP.progress ?? 0}/${totalTarget}</b></div>
                        <div style="font-size: 11.5px; color: #94A3B8; margin-top: 2px;">Точных: <b>${myP.correct_answers ?? 0}</b> • Ошибок: <b>${myP.mistakes ?? 0}</b></div>
                    </div>
                    <div id="duel-res-opp-card" style="background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(248, 113, 113, 0.35); border-radius: 14px; padding: 16px;">
                        <div style="font-size: 12.5px; color: #CBD5E1; font-weight: 700;">⚔️ ${escapeHtml(oppP.name || 'Соперник')}</div>
                        <div style="font-size: 32px; font-weight: 900; color: #F87171; margin: 6px 0;">${oppP.score ?? 0}</div>
                        <div style="font-size: 11.5px; color: #94A3B8;">Прогресс: <b>${oppP.progress ?? 0}/${totalTarget}</b></div>
                        <div style="font-size: 11.5px; color: #94A3B8; margin-top: 2px;">Точных: <b>${oppP.correct_answers ?? 0}</b> • Ошибок: <b>${oppP.mistakes ?? 0}</b></div>
                    </div>
                </div>

                <div style="display: flex; gap: 10px; flex-wrap: wrap;">
                    <button id="duel-back-to-map-btn" type="button" style="flex: 1; min-width: 140px; padding: 12px; background: #2563EB; border: none; border-radius: 12px; color: #FFFFFF; font-size: 13.5px; font-weight: 700; cursor: pointer;">🗺️ Вернуться на карту</button>
                    <button id="duel-rematch-btn" type="button" style="flex: 1; min-width: 130px; padding: 12px; background: rgba(245, 158, 11, 0.16); border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 12px; color: #FBBF24; font-size: 13.5px; font-weight: 700; cursor: pointer;">⚔️ Новая дуэль</button>
                    <button id="duel-exit-btn" type="button" style="flex: 1; min-width: 120px; padding: 12px; background: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 12px; color: #CBD5E1; font-size: 13.5px; font-weight: 600; cursor: pointer;">🏠 На главную</button>
                </div>
            </div>
        `;
        document.body.appendChild(modal);

        const cleanupMatchUI = () => {
            modal.remove();
            const hud = document.getElementById('geoatlas-duel-live-hud');
            if (hud) hud.remove();
            clearDuelQueryParams();
            if (isPuzzleMode) {
                exitPuzzleMode(true);
            } else {
                this.teardownGameplayUiAfterMatch();
                if (typeof exitQuizDirectly === 'function') exitQuizDirectly();
            }
        };

        document.getElementById('duel-back-to-map-btn').onclick = () => {
            cleanupMatchUI();
        };

        document.getElementById('duel-rematch-btn').onclick = () => {
            cleanupMatchUI();
            this.openModal();
        };

        document.getElementById('duel-exit-btn').onclick = () => {
            modal.remove();
            const hud = document.getElementById('geoatlas-duel-live-hud');
            if (hud) hud.remove();
            window.location.href = '/index.html';
        };
    },

    injectStyles() {
        if (document.getElementById('geoatlas-duel-styles')) return;
        const style = document.createElement('style');
        style.id = 'geoatlas-duel-styles';
        style.textContent = `
            #geoatlas-duel-live-hud {
                position: fixed;
                top: 66px;
                left: 50%;
                transform: translateX(-50%);
                z-index: 9999;
                width: min(680px, calc(100vw - 660px));
                min-width: 360px;
                max-width: calc(100vw - 24px);
                pointer-events: none;
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            }
            @media (max-width: 1023.98px) {
                #geoatlas-duel-live-hud {
                    top: 10px;
                    left: 50%;
                    transform: translateX(-50%);
                    width: min(560px, calc(100vw - 136px));
                    min-width: 0;
                    max-width: calc(100vw - 20px);
                }
            }
            @media (max-width: 640px) {
                #geoatlas-duel-live-hud {
                    top: 64px;
                    width: calc(100vw - 16px);
                    max-width: 460px;
                }
                .duel-hud-container {
                    display: grid !important;
                    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
                    align-items: center;
                    gap: 6px !important;
                    padding: 7px 10px !important;
                    border-radius: 14px !important;
                }
                .duel-box-header {
                    font-size: 11.5px !important;
                    gap: 4px !important;
                }
                .duel-score {
                    padding: 1px 5px !important;
                    font-size: 10px !important;
                }
                .duel-sub-info {
                    font-size: 9.5px !important;
                    white-space: nowrap;
                    overflow: hidden;
                    text-overflow: ellipsis;
                }
                .duel-vs-title {
                    font-size: 9.5px !important;
                }
                .duel-vs-badge {
                    font-size: 9.5px !important;
                    padding: 2px 5px !important;
                }
                .duel-surrender-btn {
                    margin-top: 4px !important;
                    padding: 3px 8px !important;
                    font-size: 9.5px !important;
                    opacity: 0.9;
                }
                .duel-event-banner {
                    max-width: calc(100vw - 24px) !important;
                    font-size: 11px !important;
                    padding: 5px 12px !important;
                }
                #geoatlas-duel-modal,
                #duel-waiting-overlay,
                #duel-results-modal,
                #duel-surrender-confirm-modal {
                    align-items: flex-end !important;
                    padding: 0 !important;
                }
                #geoatlas-duel-modal > div,
                #duel-waiting-overlay > div,
                #duel-results-modal > div,
                #duel-surrender-confirm-modal > div {
                    max-width: 100% !important;
                    width: 100% !important;
                    max-height: 92dvh !important;
                    overflow-y: auto !important;
                    -webkit-overflow-scrolling: touch;
                    border-radius: 20px 20px 0 0 !important;
                    padding: 20px 16px !important;
                    box-sizing: border-box !important;
                }
                #duel-waiting-room-code,
                #duel-room-code-display {
                    font-size: clamp(24px, 7.5vw, 34px) !important;
                    letter-spacing: 2px !important;
                }
                #geoatlas-duel-modal div[style*="grid-template-columns: 1fr 1fr"],
                #duel-results-modal div[style*="grid-template-columns: 1fr 1fr"] {
                    grid-template-columns: 1fr !important;
                }
            }
            @media (max-height: 540px) {
                #geoatlas-duel-live-hud {
                    top: 6px !important;
                }
                .duel-hud-container {
                    padding: 5px 10px !important;
                    gap: 6px !important;
                }
                #geoatlas-duel-modal > div,
                #duel-waiting-overlay > div,
                #duel-results-modal > div,
                #duel-surrender-confirm-modal > div {
                    max-height: 94dvh !important;
                    overflow-y: auto !important;
                    padding: 14px 16px !important;
                }
            }
            .duel-hud-container {
                display: flex;
                align-items: center;
                gap: 16px;
                background: rgba(11, 17, 32, 0.94);
                border: 1.5px solid rgba(255, 255, 255, 0.14);
                backdrop-filter: blur(12px);
                border-radius: 18px;
                padding: 10px 18px;
                box-shadow: 0 12px 35px rgba(0, 0, 0, 0.65);
                pointer-events: auto;
            }
            .duel-player-box {
                flex: 1;
                display: flex;
                flex-direction: column;
                gap: 4px;
                min-width: 0;
            }
            .duel-box-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 6px;
                font-size: 13.5px;
                font-weight: 700;
                color: #FFFFFF;
            }
            .duel-name {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .duel-score {
                background: rgba(37, 99, 235, 0.2);
                border: 1px solid #2563EB;
                color: #93C5FD;
                padding: 2px 8px;
                border-radius: 6px;
                font-size: 11.5px;
                flex-shrink: 0;
            }
            .opp-score {
                background: rgba(239, 68, 68, 0.2);
                border-color: #EF4444;
                color: #FCA5A5;
            }
            .duel-bar-track {
                width: 100%;
                height: 8px;
                background: rgba(255, 255, 255, 0.08);
                border-radius: 999px;
                overflow: hidden;
            }
            .duel-bar-fill {
                height: 100%;
                transition: width 0.35s ease;
            }
            .my-fill {
                background: linear-gradient(90deg, #2563EB, #10B981);
            }
            .opp-fill {
                background: linear-gradient(90deg, #EF4444, #F59E0B);
            }
            .duel-sub-info {
                font-size: 11px;
                color: #94A3B8;
            }
            .duel-vs-box {
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: 4px;
                flex-shrink: 0;
            }
            .duel-vs-title {
                font-size: 10.5px;
                font-weight: 900;
                letter-spacing: 0.8px;
                color: #F59E0B;
            }
            .duel-vs-badge {
                background: rgba(245, 158, 11, 0.15);
                border: 1px solid #F59E0B;
                color: #FBBF24;
                padding: 2px 8px;
                border-radius: 6px;
                font-size: 10.5px;
                font-weight: 800;
            }
            .duel-surrender-btn {
                margin-top: 2px;
                background: rgba(239, 68, 68, 0.15);
                border: 1px solid rgba(239, 68, 68, 0.5);
                color: #FCA5A5;
                font-size: 10.5px;
                font-weight: 700;
                padding: 3px 10px;
                border-radius: 6px;
                cursor: pointer;
                transition: all 0.2s;
            }
            .duel-surrender-btn:hover {
                background: #EF4444;
                color: #FFFFFF;
                border-color: #EF4444;
            }
            .duel-event-banner {
                margin: 8px auto 0 auto;
                width: max-content;
                max-width: 440px;
                padding: 6px 14px;
                background: rgba(15, 23, 42, 0.94);
                border: 1px solid #38BDF8;
                border-radius: 999px;
                color: #E0F2FE;
                font-size: 12px;
                font-weight: 600;
                box-shadow: 0 4px 15px rgba(0, 0, 0, 0.4);
                text-align: center;
                opacity: 0;
                transform: translateY(-10px);
                transition: all 0.3s ease;
                pointer-events: none;
            }
            @media (max-width: 720px) {
                .duel-hud-container {
                    flex-direction: column;
                    gap: 8px;
                    padding: 10px 12px;
                }
                .duel-player-box {
                    width: 100%;
                }
            }
        `;
        document.head.appendChild(style);
    }
};

window.DuelManager = DuelManager;
window.openDuelModal = (code) => DuelManager.openModal(code);
window.closeDuelModal = () => DuelManager.closeModal();
window.syncPendingResultsQueue = syncPendingResultsQueue;
window.checkActiveQuizDraft = checkActiveQuizDraft;
window.saveActiveQuizDraft = saveActiveQuizDraft;
window.clearActiveQuizDraft = clearActiveQuizDraft;

// Автопроверка параметров URL для дуэли и очистка таймеров при уходе со страницы
if (typeof window !== 'undefined') {
    window.addEventListener('load', () => {
        DuelManager.initFromUrl();
    });
    window.addEventListener('pagehide', () => {
        DuelManager.clearAllTimers();
    });
}

// ================= ГЕОГРАФИЧЕСКИЙ ПАСПОРТ ТЕРРИТОРИИ (ЭТАП 2) =================
const PASSPORT_REGIONS = {
    '60': {
        key: 'rostov',
        url: '/public/maps/rostov_passports.json',
        legacyOktmoMap: {},
    },
    '03': {
        key: 'krasnodar',
        url: '/public/maps/krasnodar_passports.json',
        legacyOktmoMap: {
            '03703000': '03501000',
            '03709000': '03504000',
            '03632000': '03532000',
            '03641000': '03541000',
            '03655000': '03555000',
        },
    },
};

window._passportsCacheByRegion = {};
window._passportsPromiseByRegion = {};
window._rostovPassportsCache = null;
window._passportCharts = [];
window._passportState = { regionKey: '', oktmo: '', center: '', tab: 'overview' };
window._passportEscBound = false;
window._passportProfileCache = {};
window._passportProfileRequest = null;
window._passportMiniMap = null;
window._passportRequestSeq = 0;

function getPassportRegionConfig(oktmo8) {
    const clean = normalizeOktmo8(oktmo8);
    if (!clean) return null;
    return PASSPORT_REGIONS[clean.slice(0, 2)] || null;
}

function canonicalizePassportOktmo(oktmo8, regionCfg) {
    const clean = normalizeOktmo8(oktmo8);
    if (!clean || !regionCfg) return clean;
    return (regionCfg.legacyOktmoMap && regionCfg.legacyOktmoMap[clean]) || clean;
}

async function loadRegionPassportsData(regionCfg) {
    if (!regionCfg) throw new Error('Регион паспорта не определён');
    const rk = regionCfg.key;
    if (window._passportsCacheByRegion[rk]) return window._passportsCacheByRegion[rk];
    if (!window._passportsPromiseByRegion[rk]) {
        window._passportsPromiseByRegion[rk] = fetch(regionCfg.url, { credentials: 'same-origin' })
            .then(async (res) => {
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                const data = await res.json();
                window._passportsCacheByRegion[rk] = data;
                if (rk === 'rostov') window._rostovPassportsCache = data;
                return data;
            })
            .catch((err) => {
                window._passportsPromiseByRegion[rk] = null;
                throw err;
            });
    }
    return window._passportsPromiseByRegion[rk];
}

function destroyPassportCharts() {
    if (Array.isArray(window._passportCharts)) {
        window._passportCharts.forEach((ch) => {
            try { ch.destroy(); } catch (e) {}
        });
    }
    window._passportCharts = [];
}

function ensurePassportModalDom() {
    let overlay = document.getElementById('territory-passport-modal');
    if (overlay) return overlay;

    overlay = document.createElement('div');
    overlay.id = 'territory-passport-modal';
    overlay.className = 'passport-overlay';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', 'passport-modal-title');
    overlay.innerHTML = `
        <div class="passport-dialog">
            <div class="passport-header">
                <div>
                    <div class="passport-eyebrow">GEOATLAS / МУНИЦИПАЛЬНЫЙ ПРОФИЛЬ</div>
                    <h2 id="passport-modal-title" class="passport-title">Географический паспорт территории</h2>
                    <div id="passport-modal-subtitle" class="passport-subtitle"></div>
                </div>
                <div class="passport-header-actions">
                    <button type="button" id="passport-pdf-btn" class="passport-action-btn">Скачать PDF</button>
                    <button type="button" id="passport-close-btn" class="passport-close-btn" aria-label="Закрыть паспорт">&times;</button>
                </div>
            </div>
            <div id="passport-tabs-bar" class="passport-tabs" role="tablist">
                <button type="button" class="passport-tab-btn active" data-tab="overview" role="tab" aria-selected="true">Обзор</button>
                <button type="button" class="passport-tab-btn" data-tab="demography" role="tab" aria-selected="false">Демография</button>
                <button type="button" class="passport-tab-btn" data-tab="economy" role="tab" aria-selected="false">Экономика</button>
                <button type="button" class="passport-tab-btn" data-tab="infrastructure" role="tab" aria-selected="false">Инфраструктура</button>
                <button type="button" class="passport-tab-btn" data-tab="nature" role="tab" aria-selected="false">Территория и природа</button>
                <button type="button" class="passport-tab-btn" data-tab="satellite" role="tab" aria-selected="false">Спутниковые наблюдения</button>
                <button type="button" class="passport-tab-btn" data-tab="sources" role="tab" aria-selected="false">Источники и методика</button>
            </div>
            <div id="passport-modal-body" class="passport-body"></div>
            <div id="passport-modal-footer" class="passport-footer"></div>
        </div>
    `;
    document.body.appendChild(overlay);

    overlay.addEventListener('click', (e) => {
        if (e.target === overlay) closeTerritoryPassport();
        if (e.target.closest('[data-passport-sources]')) {
            window._passportState.tab = 'sources';
            renderActivePassportView();
        }
    });
    const closeBtn = document.getElementById('passport-close-btn');
    if (closeBtn) closeBtn.addEventListener('click', closeTerritoryPassport);
    document.getElementById('passport-pdf-btn').addEventListener('click', exportTerritoryPassportPdf);
    overlay.querySelector('#passport-modal-body').addEventListener('click', (event) => {
        const neighbor = event.target.closest('.passport-neighbor');
        if (neighbor) openTerritoryPassport(neighbor.dataset.oktmo, '');
        const hydro = event.target.closest('#passport-hydro-btn');
        if (hydro) loadPassportHydrography(hydro);
    });

    const tabsBar = document.getElementById('passport-tabs-bar');
    if (tabsBar) {
        tabsBar.addEventListener('click', (e) => {
            const btn = e.target.closest('.passport-tab-btn');
            if (!btn) return;
            const nextTab = btn.getAttribute('data-tab');
            if (nextTab && nextTab !== window._passportState.tab) {
                window._passportState.tab = nextTab;
                renderActivePassportView();
            }
        });
    }

    if (!window._passportEscBound) {
        window._passportEscBound = true;
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                const modal = document.getElementById('territory-passport-modal');
                if (modal && modal.classList.contains('open')) {
                    closeTerritoryPassport();
                }
            }
        });
    }
    return overlay;
}

function closeTerritoryPassport() {
    destroyPassportCharts();
    if (window._passportProfileRequest) window._passportProfileRequest.abort();
    disposePassportMiniMap();
    const overlay = document.getElementById('territory-passport-modal');
    if (overlay) overlay.classList.remove('open');
}

function disposePassportMiniMap() {
    const map = window._passportMiniMap;
    window._passportMiniMap = null;
    if (!map) return;
    try { map.remove(); } catch (_) { map.off(); }
}

function formatPassportVal(val, unit, signed = false) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
        return 'Нет данных';
    }
    const num = Number(val);
    const prefix = signed && num > 0 ? '+' : '';
    const formatted = num.toLocaleString('ru-RU', { maximumFractionDigits: 2 });
    return unit ? `${prefix}${formatted} ${unit}` : `${prefix}${formatted}`;
}

const PASSPORT_DICT_LINKS = {
    'Среднегодовая численность населения': 'chislennost-naseleniya',
    'Численность населения (среднегодовая)': 'chislennost-naseleniya',
    'Плотность населения': 'plotnost-naseleniya',
    'Естественный прирост (убыль)': 'estestvennyy-prirost',
    'Число родившихся': 'rozhdaemost',
    'Число умерших': 'smertnost',
    'Инвестиции в основной капитал на душу населения': 'investicii-na-dushu',
    'Продукция сельского хозяйства': 'valovyy-produkt-sh',
    'Ввод жилых домов': 'vvod-zhilya',
};

function buildPassportKpiCard(title, indObj, indMeta, extraNote = '', signed = false) {
    const val = indObj ? indObj.latest_value : null;
    const yr = indObj && indObj.latest_year ? `${indObj.latest_year} г.` : 'год не указан';
    const unit = (indMeta && indMeta.unit) || '';
    const code = (indMeta && indMeta.code) || '—';
    const valText = formatPassportVal(val, unit, signed);
    const extraHtml = extraNote ? ` · ${escapeHtml(extraNote)}` : '';
    const formulaHtml = indMeta && indMeta.derived_formula
        ? ` · Расчёт: ${escapeHtml(indMeta.derived_formula)}`
        : '';
    const dictSlug = PASSPORT_DICT_LINKS[title];
    const dictLinkHtml = dictSlug
        ? ` <a href="/dictionary/${dictSlug}" target="_blank" rel="noopener noreferrer" title="Открыть определение термина в Географическом словаре" style="margin-left:5px;text-decoration:none;font-size:12px;">📖</a>`
        : '';
    return `
        <div class="passport-kpi">
            <div class="passport-kpi-label">${escapeHtml(title)}${dictLinkHtml}</div>
            <div class="passport-kpi-val">${escapeHtml(valText)}</div>
            <div class="passport-kpi-meta">Актуальность: ${escapeHtml(yr)} · Код: ${escapeHtml(code)}${formulaHtml}${extraHtml} · Источник: Росстат / «Если быть точным»</div>
        </div>
    `;
}

function renderPassportLineChart(canvasId, labels, datasets, unitLabel, beginAtZero = false) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === 'undefined') return;
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    const gridColor = isDark ? 'rgba(148, 163, 184, 0.16)' : '#E2E8F0';
    const tickColor = isDark ? '#CBD5E1' : '#475569';

    const ch = new Chart(canvas, {
        type: 'line',
        data: { labels, datasets },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: {
                    display: datasets.length > 1,
                    labels: { color: tickColor, boxWidth: 12, font: { size: 11 } },
                },
                tooltip: {
                    callbacks: {
                        label: (ctx) => {
                            const raw = ctx.raw;
                            if (raw === null || raw === undefined) return ` ${ctx.dataset.label}: Нет данных`;
                            return ` ${ctx.dataset.label}: ${Number(raw).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} ${unitLabel}`;
                        },
                    },
                },
            },
            scales: {
                x: { ticks: { color: tickColor, font: { size: 10 } }, grid: { display: false } },
                y: {
                    beginAtZero,
                    ticks: {
                        color: tickColor,
                        font: { size: 10 },
                        callback: (v) => Number(v).toLocaleString('ru-RU'),
                    },
                    grid: { color: gridColor },
                },
            },
        },
    });
    window._passportCharts.push(ch);
}

function passportComparison(data, territory, key) {
    const indicator = territory.indicators && territory.indicators[key];
    if (!indicator || indicator.latest_year == null || indicator.latest_value == null) return null;
    const year = String(indicator.latest_year);
    const values = Object.values(data.territories || {}).map((item) => {
        const series = item.indicators && item.indicators[key] && item.indicators[key].series;
        return series && series[year] != null ? Number(series[year]) : null;
    }).filter((value) => value != null && Number.isFinite(value));
    if (values.length < 2) return null;
    const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
    const value = Number(indicator.latest_value);
    return { year, mean, value, difference: value - mean,
        relative: mean !== 0 ? (value - mean) / Math.abs(mean) * 100 : null,
        rank: 1 + values.filter((other) => other > value).length,
        covered: values.length, total: Object.keys(data.territories || {}).length };
}

function passportComparisonHtml(title, data, territory, key, unit) {
    const comparison = passportComparison(data, territory, key);
    if (!comparison) return '';
    const pct = comparison.relative == null ? 'не определяется' : formatPassportVal(comparison.relative, '%', true);
    return `<div class="passport-comparison">
        <div><strong>${escapeHtml(title)}</strong><small>${comparison.year} г. · ${comparison.covered} из ${comparison.total} МО</small></div>
        <div class="passport-comparison-values"><span>${escapeHtml(formatPassportVal(comparison.value, unit))}</span><span>Среднее по МО: ${escapeHtml(formatPassportVal(comparison.mean, unit))}</span></div>
        <div class="passport-comparison-track"><span style="width:${Math.max(3, Math.min(100, comparison.mean > 0 ? comparison.value / (comparison.mean * 2) * 100 : 50))}%"></span></div>
        <small>Отклонение: ${escapeHtml(formatPassportVal(comparison.difference, unit, true))} (${escapeHtml(pct)}). Позиция по величине: ${comparison.rank} из ${comparison.covered}. Простое среднее значений МО, не официальный показатель региона.</small>
    </div>`;
}

function passportAdjacentChange(territory, key) {
    const series = territory.indicators && territory.indicators[key] && territory.indicators[key].series;
    if (!series) return null;
    const years = Object.keys(series).filter((y) => series[y] != null).sort();
    if (years.length < 2) return null;
    const latest = years[years.length - 1], previous = years[years.length - 2];
    if (Number(latest) - Number(previous) !== 1) return null;
    if (territory.legacy_oktmo && Number(previous) < 2025 && Number(latest) >= 2025) return null;
    const from = Number(series[previous]), to = Number(series[latest]);
    return { previous, latest, absolute: to - from, relative: from !== 0 ? (to - from) / Math.abs(from) * 100 : null };
}

function passportSummary(data, territory, profile) {
    const statements = [];
    const population = passportAdjacentChange(territory, 'population_avg');
    if (population) statements.push(`Среднегодовая численность населения ${population.absolute >= 0 ? 'увеличилась' : 'сократилась'} на ${formatPassportVal(Math.abs(population.absolute), 'чел.')} между ${population.previous} и ${population.latest} гг. (БД ПМО).`);
    const growth = territory.indicators && territory.indicators.natural_growth;
    if (growth && growth.latest_value != null) statements.push(`${Number(growth.latest_value) >= 0 ? 'Естественный прирост' : 'Естественная убыль'} в ${growth.latest_year} г.: ${formatPassportVal(growth.latest_value, 'чел.', true)}; расчёт: родившиеся минус умершие.`);
    const wage = passportComparison(data, territory, 'average_wage');
    if (wage && wage.relative != null) statements.push(`Номинальная зарплата работников крупных и средних предприятий и НКО в ${wage.year} г. ${wage.difference >= 0 ? 'выше' : 'ниже'} простого среднего по ${wage.covered} МО на ${formatPassportVal(Math.abs(wage.relative), '%')}.`);
    const land = profile && profile.land_cover && profile.land_cover.years && profile.land_cover.years['2021'];
    const classes = profile && profile.land_cover_metadata && profile.land_cover_metadata.classes;
    if (land && classes) {
        const dominant = Object.entries(land.classes || {}).filter(([, v]) => v && v.share_pct != null).sort((a, b) => b[1].share_pct - a[1].share_pct)[0];
        if (dominant && classes[dominant[0]]) statements.push(`По ESA WorldCover 2021 крупнейший класс валидного покрытия — ${classes[dominant[0]].name.toLowerCase()} (${formatPassportVal(dominant[1].share_pct, '%')}); различия версий 2020/2021 не трактуются как изменение.`);
    }
    return statements.length ? `<ul class="passport-summary">${statements.map((s) => `<li>${escapeHtml(s)}</li>`).join('')}</ul>` : '<p>Для краткой характеристики недостаточно сопоставимых данных.</p>';
}

function renderPassportMiniMap(profile) {
    const container = document.getElementById('passport-mini-map');
    if (!container || !profile || !profile.feature || !profile.feature.geojson || typeof L === 'undefined') return;
    disposePassportMiniMap();
    const map = L.map(container, { zoomControl: true, scrollWheelZoom: false, attributionControl: true, preferCanvas: true });
    window._passportMiniMap = map;
    const tileStyle = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark_all' : 'voyager';
    let miniUsingFallback = false;
    const miniLayer = L.tileLayer(`/tiles/carto/${tileStyle}/{z}/{x}/{y}.png`, {
        attribution: '&copy; OpenStreetMap contributors &copy; CARTO', maxZoom: 18,
    }).addTo(map);
    miniLayer.on('tileerror', () => {
        if (miniUsingFallback) return;
        miniUsingFallback = true;
        miniLayer.setUrl('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}');
    });
    const selected = L.geoJSON(profile.feature.geojson, { style: { color: '#1D4ED8', weight: 2, fillColor: '#3B82F6', fillOpacity: 0.23 } });
    map.fitBounds(selected.getBounds().pad(0.1));
    (profile.neighbors || []).forEach((neighbor) => {
        if (neighbor.geojson) L.geoJSON(neighbor.geojson, { style: { color: '#94A3B8', weight: 1, fillColor: '#CBD5E1', fillOpacity: 0.18 } }).addTo(map);
    });
    selected.addTo(map);
    map._passportSelected = selected;
    if (profile.center && Number.isFinite(Number(profile.center.lat)) && Number.isFinite(Number(profile.center.lon))) {
        L.circleMarker([profile.center.lat, profile.center.lon], { radius: 5, color: '#0F172A', fillColor: '#F59E0B', fillOpacity: 1, weight: 1 })
            .bindTooltip(`Административный центр: ${profile.center.name}`).addTo(map);
    }
    setTimeout(() => { if (window._passportMiniMap === map) map.invalidateSize(); }, 50);
}

function passportFeatureIntersects(feature, bounds) {
    const stack = [feature && feature.geometry && feature.geometry.coordinates];
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    while (stack.length) {
        const part = stack.pop();
        if (!Array.isArray(part)) continue;
        if (typeof part[0] === 'number' && typeof part[1] === 'number') {
            minX = Math.min(minX, part[0]); maxX = Math.max(maxX, part[0]);
            minY = Math.min(minY, part[1]); maxY = Math.max(maxY, part[1]);
        } else part.forEach((item) => stack.push(item));
    }
    return minX <= bounds.getEast() && maxX >= bounds.getWest() && minY <= bounds.getNorth() && maxY >= bounds.getSouth();
}

async function loadPassportHydrography(button) {
    const map = window._passportMiniMap;
    const { regionKey, oktmo } = window._passportState;
    const profile = window._passportProfileCache[`${regionKey}:${oktmo}`];
    if (!map || !profile || !profile.hydro_urls || button.disabled) return;
    button.disabled = true;
    button.textContent = 'Загрузка рек и водоёмов…';
    document.getElementById('passport-mini-map').classList.add('expanded');
    map.invalidateSize();
    const bounds = map.getBounds().pad(0.25);
    try {
        for (const kind of ['water_bodies', 'rivers']) {
            const url = profile.hydro_urls[kind];
            if (!url) continue;
            const response = await fetch(url, { signal: window._passportProfileRequest && window._passportProfileRequest.signal });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const geojson = await response.json();
            if (window._passportMiniMap !== map) return;
            L.geoJSON(geojson, { filter: (feature) => passportFeatureIntersects(feature, bounds), noClip: true,
                style: kind === 'rivers' ? { color: '#0284C7', weight: 2.5, opacity: .9, noClip: true }
                    : { color: '#0284C7', weight: 1, fillColor: '#38BDF8', fillOpacity: .65, noClip: true },
                onEachFeature: (feature, layer) => {
                    const name = feature.properties && (feature.properties.display_name || feature.properties.NAME_RU || feature.properties.NAME);
                    if (name) layer.bindTooltip(String(name));
                } }).addTo(map);
            if (map._passportSelected) map._passportSelected.bringToFront();
        }
        button.textContent = 'Гидрография показана';
    } catch (error) {
        if (error && error.name === 'AbortError') return;
        console.warn('Не удалось показать гидрографию в мини-карте', error);
        button.disabled = false;
        button.textContent = 'Повторить загрузку гидрографии';
    }
}

function renderPassportBarChart(canvasId, labels, datasets, unitLabel) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === 'undefined') return;
    const chart = new Chart(canvas, {
        type: 'bar', data: { labels, datasets },
        options: { responsive: true, maintainAspectRatio: false,
            plugins: { legend: { labels: { color: getComputedStyle(document.documentElement).getPropertyValue('--text-primary') || '#334155' } },
                tooltip: { callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${ctx.raw == null ? 'Нет данных' : formatPassportVal(ctx.raw, unitLabel, true)}` } } },
            scales: { x: { stacked: false }, y: { ticks: { callback: (v) => Number(v).toLocaleString('ru-RU') } } } },
    });
    window._passportCharts.push(chart);
}

function renderActivePassportView() {
    destroyPassportCharts();
    disposePassportMiniMap();
    const rk = window._passportState.regionKey || 'rostov';
    const data = window._passportsCacheByRegion[rk] || (rk === 'rostov' ? window._rostovPassportsCache : null);
    const body = document.getElementById('passport-modal-body');
    const titleEl = document.getElementById('passport-modal-title');
    const subEl = document.getElementById('passport-modal-subtitle');
    const footerEl = document.getElementById('passport-modal-footer');
    if (!data || !body) return;

    const oktmo = window._passportState.oktmo;
    const profile = window._passportProfileCache[`${rk}:${oktmo}`] || null;
    const territory = data.territories && data.territories[oktmo];
    const meta = data.metadata || {};
    const indMeta = meta.indicators || {};

    document.querySelectorAll('#passport-tabs-bar .passport-tab-btn').forEach((btn) => {
        const active = btn.getAttribute('data-tab') === window._passportState.tab;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });

    if (!territory) {
        if (titleEl) titleEl.textContent = 'Данные территории не найдены';
        if (subEl) subEl.innerHTML = `<span>ОКТМО: ${escapeHtml(oktmo || 'не определён')}</span>`;
        body.innerHTML = `<div class="passport-state-box">Нет статистических данных для территории с ОКТМО ${escapeHtml(oktmo || '—')}. Базовая карточка района на карте остаётся доступной.</div>`;
        return;
    }

    const centerText = window._passportState.center ? ` · Центр: ${escapeHtml(window._passportState.center)}` : '';
    const legacyText = territory.legacy_oktmo ? ` (до 2025 г.: ${escapeHtml(territory.legacy_oktmo)})` : '';
    if (window.GeoAtlasWorkspace?.context && rk && territory.oktmo) {
        window.GeoAtlasWorkspace.context.save({
            region: rk,
            oktmo: territory.oktmo,
            module: 'map',
            label: territory.name,
            path: `/map/${encodeURIComponent(rk)}?passport=${encodeURIComponent(territory.oktmo)}`,
        });
    }
    if (titleEl) titleEl.textContent = territory.name;
    if (subEl) {
        subEl.innerHTML = `
            <span class="passport-badge">${escapeHtml(territory.type)}</span>
            <span>${escapeHtml(meta.region || '')} · <a href="/dictionary/oktmo" target="_blank" rel="noopener noreferrer" title="Что такое ОКТМО?" style="color:inherit;text-decoration:underline dotted;">ОКТМО</a>: <strong>${escapeHtml(territory.oktmo)}</strong>${legacyText}${centerText}</span>
        `;
    }

    const inds = territory.indicators || {};
    const tab = window._passportState.tab;

    if (tab === 'overview') {
        const areaText = territory.area_km2 !== null && territory.area_km2 !== undefined
            ? `${Number(territory.area_km2).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} км²`
            : 'Нет данных';
        body.innerHTML = `
            <div class="passport-hero">
                <div class="passport-map-card"><div id="passport-mini-map" class="passport-mini-map" aria-label="Положение муниципалитета на карте"></div>
                    <button type="button" id="passport-hydro-btn" class="passport-map-expand">Развернуть карту · показать реки и водоёмы</button>
                    <a href="/map/${encodeURIComponent(rk)}" target="_blank" rel="noopener noreferrer">Открыть региональную карту ↗</a></div>
                <div class="passport-hero-stats"><div class="passport-grid">
                <div class="passport-kpi">
                    <div class="passport-kpi-label">Площадь территории</div>
                    <div class="passport-kpi-val">${escapeHtml(areaText)}</div>
                    <div class="passport-kpi-meta">Рассчитано по геометрии OSM (равновеликая проекция Альберса)</div>
                </div>
                ${buildPassportKpiCard('Среднегодовая численность населения', inds.population_avg, indMeta.population_avg)}
                ${buildPassportKpiCard('Плотность населения', inds.population_density, indMeta.population_density)}
                ${buildPassportKpiCard('Среднемесячная зарплата', inds.average_wage, indMeta.average_wage, 'номинальная')}
                ${buildPassportKpiCard('Инвестиции на душу', inds.investments_per_capita, indMeta.investments_per_capita, 'без бюджетных средств')}
                ${buildPassportKpiCard('Естественный прирост (убыль)', inds.natural_growth, indMeta.natural_growth, '', true)}
                </div></div></div>
            <section class="passport-section"><h3>Краткая характеристика территории</h3>${passportSummary(data, territory, profile)}</section>
            <div class="passport-cross-links" style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                <a href="/timeline?region=${encodeURIComponent(rk)}&oktmo=${encodeURIComponent(territory.oktmo)}" class="passport-trigger-btn" style="text-decoration:none;">⏳ Атлас во времени</a>
                <a href="/studio?region=${encodeURIComponent(rk)}&oktmo=${encodeURIComponent(territory.oktmo)}&source=history" class="passport-trigger-btn" style="text-decoration:none;">🎨 Map Studio</a>
                <a href="/analytics?region=${encodeURIComponent(rk)}&oktmo=${encodeURIComponent(territory.oktmo)}" class="passport-trigger-btn" style="text-decoration:none;">📊 Аналитика</a>
                <a href="/laboratory?region=${encodeURIComponent(rk)}&oktmo=${encodeURIComponent(territory.oktmo)}" class="passport-trigger-btn" style="text-decoration:none;">🧪 Лаборатория</a>
                <a href="/practicum?region=${encodeURIComponent(rk)}" class="passport-trigger-btn" style="text-decoration:none;">🎯 Практикум</a>
                <a href="/dictionary/plotnost-naseleniya" class="passport-trigger-btn" style="text-decoration:none;">📖 Словарь</a>
            </div>
        `;
        if (profile?.statistics && Object.keys(profile.statistics).length) {
            const section = document.createElement('section');
            section.className = 'passport-section passport-extra';
            section.innerHTML = '<h3>Дополнительные показатели</h3><input type="search" aria-label="Поиск показателей" placeholder="Поиск показателей" style="max-width:100%"><p>По современным границам муниципалитетов</p>';
            const groups = new Map();
            for (const item of Object.values(profile.statistics)) {
                if (!groups.has(item.category)) {
                    const group = document.createElement('details');
                    const title = document.createElement('summary');
                    title.textContent = item.category;
                    group.append(title);
                    groups.set(item.category, group);
                    section.append(group);
                }
                const row = document.createElement('p');
                const values = Object.entries(item.series).reverse().map(([year, v]) =>
                    year + ' — ' + (v === null ? 'нет данных' : v.toFixed(item.precision) + ' ' + item.unit));
                row.textContent = item.name + ' · ' + values.join(' · ') + '. ' + item.attribution +
                    ' · № ' + item.dataset_version + '. ' + item.methodology + ' · ' + item.source_url;
                groups.get(item.category).append(row);
            }
            section.querySelector('input').oninput = event => {
                const query = event.target.value.toLowerCase();
                for (const group of groups.values()) {
                    for (const row of group.querySelectorAll('p')) row.hidden = !row.textContent.toLowerCase().includes(query);
                    group.hidden = !group.querySelector('p:not([hidden])');
                    group.open = !!query;
                }
            };
            body.append(section);
        }
        renderPassportMiniMap(profile);
    } else if (tab === 'satellite') {
        body.innerHTML = '<div class="passport-state-box">Загружаются наблюдения Sentinel-2…</div>';
        Promise.all(['spring', 'summer', 'autumn'].map((period) =>
            fetch(`/api/remote-sensing/municipality?${new URLSearchParams({ region: rk, period, index: 'ndvi', oktmo })}`)
                .then((response) => response.ok ? response.json() : null).catch(() => null)))
            .then((rows) => {
                if (window._passportState.regionKey !== rk || window._passportState.oktmo !== oktmo ||
                    window._passportState.tab !== 'satellite') return;
                const valid = rows.filter((row) => row && row.valid_area_m2 > 0);
                body.innerHTML = valid.length ? `<section class="passport-section"><h3>NDVI · пилот Sentinel-2 L2A, 2025</h3>
                    <p>Значения рассчитаны только внутри небольшого пересечения с участком наблюдения. Они не характеризуют весь муниципалитет.</p>
                    <table><thead><tr><th>Дата</th><th>Среднее</th><th>Медиана</th><th>P10–P90</th><th>Валидно в пилоте</th></tr></thead><tbody>${valid.map((row) =>
                        `<tr><td>${escapeHtml(row.date.slice(0, 10))}</td><td>${formatPassportVal(row.mean, '')}</td><td>${formatPassportVal(row.median, '')}</td>
                        <td>${formatPassportVal(row.p10, '')}–${formatPassportVal(row.p90, '')}</td>
                        <td>${formatPassportVal(row.valid_area_m2 / 1e6, 'км²')} / ${formatPassportVal(row.total_area_m2 / 1e6, 'км²')}</td></tr>`).join('')}</tbody></table>
                    <p>Численная сетка 20 м; облака, тени и NoData исключены. Источник: Copernicus Sentinel data 2025 / Element 84.</p>
                    <a href="/remote-sensing?region=${encodeURIComponent(rk)}&oktmo=${encodeURIComponent(oktmo)}">Открыть спутниковый анализ</a></section>` :
                    '<div class="passport-state-box">Для этой территории подтверждённых численных наблюдений внутри пилотного участка нет.</div>';
            });
    } else if (tab === 'demography') {
        const popSeries = (inds.population_avg && inds.population_avg.series) || {};
        const popYears = Object.keys(popSeries).sort();
        const bSeries = (inds.births && inds.births.series) || {};
        const dSeries = (inds.deaths && inds.deaths.series) || {};
        const bdYears = Array.from(new Set([...Object.keys(bSeries), ...Object.keys(dSeries)])).sort();
        const nSeries = (inds.natural_growth && inds.natural_growth.series) || {};
        const mSeries = (inds.migration_growth && inds.migration_growth.series) || {};
        const growthYears = Array.from(new Set([...Object.keys(nSeries), ...Object.keys(mSeries)])).sort();

        body.innerHTML = `
            <div class="passport-grid">
                ${buildPassportKpiCard('Численность населения (среднегодовая)', inds.population_avg, indMeta.population_avg)}
                ${buildPassportKpiCard('Число родившихся', inds.births, indMeta.births)}
                ${buildPassportKpiCard('Число умерших', inds.deaths, indMeta.deaths)}
                ${buildPassportKpiCard('Естественный прирост (убыль)', inds.natural_growth, indMeta.natural_growth, '', true)}
                ${buildPassportKpiCard('Миграционный прирост (убыль)', inds.migration_growth, indMeta.migration_growth, '', true)}
            </div>
            <div class="passport-chart-card">
                <div class="passport-chart-title">Динамика среднегодовой численности населения</div>
                <div class="passport-chart-sub">Код ${escapeHtml((indMeta.population_avg && indMeta.population_avg.code) || '41.8112013')} · Единица: человек · Источник: Росстат / «Если быть точным»</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-pop"></canvas></div>
            </div>
            <div class="passport-chart-card">
                <div class="passport-chart-title">Рождаемость и смертность (число человек в год)</div>
                <div class="passport-chart-sub">Коды 31.8112003 и 31.8112001 · Единица: человек · Пропуски отображаются разрывом линии</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-bd"></canvas></div>
            </div>
            <div class="passport-chart-card"><div class="passport-chart-title">Естественное и миграционное движение</div>
                <div class="passport-chart-sub">Человек в год · положительные и отрицательные значения показаны относительно нуля</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-growth"></canvas></div></div>
        `;
        renderPassportLineChart(
            'passport-chart-pop',
            popYears,
            [{
                label: 'Население',
                data: popYears.map((y) => (popSeries[y] === undefined ? null : popSeries[y])),
                borderColor: '#2563EB',
                backgroundColor: 'rgba(37, 99, 235, 0.12)',
                tension: 0.25,
                spanGaps: false,
                fill: true,
            }],
            'чел.',
            false
        );
        renderPassportLineChart(
            'passport-chart-bd',
            bdYears,
            [
                {
                    label: 'Родившихся',
                    data: bdYears.map((y) => (bSeries[y] === undefined ? null : bSeries[y])),
                    borderColor: '#10B981',
                    backgroundColor: 'rgba(16, 185, 129, 0.1)',
                    tension: 0.25,
                    spanGaps: false,
                },
                {
                    label: 'Умерших',
                    data: bdYears.map((y) => (dSeries[y] === undefined ? null : dSeries[y])),
                    borderColor: '#EF4444',
                    backgroundColor: 'rgba(239, 68, 68, 0.1)',
                    tension: 0.25,
                    spanGaps: false,
                },
            ],
            'чел.',
            true
        );
        renderPassportBarChart('passport-chart-growth', growthYears, [
            { label: 'Естественный прирост / убыль', data: growthYears.map((y) => nSeries[y] ?? null), backgroundColor: '#2563EB' },
            { label: 'Миграционный прирост / убыль', data: growthYears.map((y) => mSeries[y] ?? null), backgroundColor: '#F59E0B' },
        ], 'чел.');
    } else if (tab === 'economy') {
        const wageSeries = (inds.average_wage && inds.average_wage.series) || {};
        const wageYears = Object.keys(wageSeries).sort();
        const invSeries = (inds.investments_per_capita && inds.investments_per_capita.series) || {};
        const invYears = Object.keys(invSeries).sort();
        const agSeries = (inds.agriculture_output && inds.agriculture_output.series) || {};
        const agYears = Object.keys(agSeries).sort();

        body.innerHTML = `
            <div class="passport-grid">
                ${buildPassportKpiCard('Среднемесячная зарплата работников крупных и средних предприятий и НКО', inds.average_wage, indMeta.average_wage, 'номинальные цены')}
                ${buildPassportKpiCard('Инвестиции в основной капитал на 1 чел.', inds.investments_per_capita, indMeta.investments_per_capita, 'номинальные цены')}
                ${buildPassportKpiCard('Продукция сельского хозяйства (все категории)', inds.agriculture_output, indMeta.agriculture_output, 'номинальные цены')}
            </div>
            <section class="passport-section"><h3>Сравнение с муниципалитетами региона</h3>
                ${passportComparisonHtml('Зарплата', data, territory, 'average_wage', '₽')}
                ${passportComparisonHtml('Инвестиции на душу', data, territory, 'investments_per_capita', '₽')}</section>
            <div class="passport-chart-card"><div class="passport-chart-title">Динамика среднемесячной начисленной зарплаты</div>
                <div class="passport-chart-sub">Работники крупных и средних предприятий и НКО · январь–декабрь · номинальные рубли</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-wage"></canvas></div></div>
            <div class="passport-chart-card">
                <div class="passport-chart-title">Инвестиции в основной капитал на душу населения (в номинальных ценах)</div>
                <div class="passport-chart-sub">Код 41.8109003 · Единица: рубль · Без бюджетных средств · Источник: Росстат / «Если быть точным»</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-inv"></canvas></div>
            </div>
            <div class="passport-chart-card">
                <div class="passport-chart-title">Продукция сельского хозяйства (хозяйства всех категорий, в номинальных ценах)</div>
                <div class="passport-chart-sub">Код 7.8007010 · Единица: тысяча рублей · Источник: Росстат / «Если быть точным»</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-agri"></canvas></div>
            </div>
        `;
        renderPassportLineChart('passport-chart-wage', wageYears, [{ label: 'Зарплата',
            data: wageYears.map((y) => wageSeries[y] ?? null), borderColor: '#1D4ED8',
            backgroundColor: 'rgba(29,78,216,.12)', spanGaps: false, fill: true }], '₽');
        renderPassportLineChart(
            'passport-chart-inv',
            invYears,
            [{
                label: 'Инвестиции на душу',
                data: invYears.map((y) => (invSeries[y] === undefined ? null : invSeries[y])),
                borderColor: '#F59E0B',
                backgroundColor: 'rgba(245, 158, 11, 0.12)',
                tension: 0.25,
                spanGaps: false,
                fill: true,
            }],
            '₽',
            true
        );
        renderPassportLineChart(
            'passport-chart-agri',
            agYears,
            [{
                label: 'Продукция с/х',
                data: agYears.map((y) => (agSeries[y] === undefined ? null : agSeries[y])),
                borderColor: '#059669',
                backgroundColor: 'rgba(5, 150, 105, 0.12)',
                tension: 0.25,
                spanGaps: false,
                fill: true,
            }],
            'тыс. ₽',
            true
        );
    } else if (tab === 'infrastructure') {
        const hSeries = (inds.housing_commissioned && inds.housing_commissioned.series) || {};
        const hYears = Object.keys(hSeries).sort();

        body.innerHTML = `
            <div class="passport-grid">
                ${buildPassportKpiCard('Введено в действие жилых домов', inds.housing_commissioned, indMeta.housing_commissioned)}
                ${buildPassportKpiCard('Места в дошкольных организациях', inds.preschool_places, indMeta.preschool_places)}
                ${buildPassportKpiCard('Воспитанники дошкольных организаций', inds.preschool_pupils, indMeta.preschool_pupils)}
            </div>
            <p class="passport-method-note">Количество мест и воспитанников приведено отдельно. Доля обеспеченности не рассчитывается: численность всех детей соответствующего возраста в этих рядах не задана.</p>
            <div class="passport-chart-card">
                <div class="passport-chart-title">Динамика ввода в действие жилых домов</div>
                <div class="passport-chart-sub">Код 37.8010001 · Единица: квадратный метр общей площади · Источник: Росстат / «Если быть точным»</div>
                <div class="passport-chart-wrap"><canvas id="passport-chart-housing"></canvas></div>
            </div>
        `;
        renderPassportLineChart(
            'passport-chart-housing',
            hYears,
            [{
                label: 'Ввод жилья',
                data: hYears.map((y) => (hSeries[y] === undefined ? null : hSeries[y])),
                borderColor: '#8B5CF6',
                backgroundColor: 'rgba(139, 92, 246, 0.12)',
                tension: 0.25,
                spanGaps: false,
                fill: true,
            }],
            'м²',
            true
        );
    } else if (tab === 'nature') {
        const lc = profile && profile.land_cover && profile.land_cover.years && profile.land_cover.years['2021'];
        const classMeta = profile && profile.land_cover_metadata && profile.land_cover_metadata.classes || {};
        const classRows = Object.entries(classMeta).map(([code, item]) => {
            const value = lc && lc.classes && lc.classes[code];
            return `<tr><td><span class="passport-class-color" style="background:${escapeHtml(item.color)}"></span>${escapeHtml(item.name)}</td>
                <td>${escapeHtml(formatPassportVal(value && value.area_km2, 'км²'))}</td><td>${escapeHtml(formatPassportVal(value && value.share_pct, '%'))}</td></tr>`;
        }).join('');
        const neighbors = profile && profile.neighbors || [];
        const tm = profile && profile.terrain_morphometry;
        const tReg = profile && profile.terrain_region_summary;
        const tSummary = (profile && profile.terrain_summary) || [];
        const terrainLink = `/maps3d?region=${encodeURIComponent(window._passportState.regionKey || 'rostov')}&view=terrain&oktmo=${encodeURIComponent(window._passportState.oktmo || '')}`;
        const terrainHtml = tm ? `
            <section class="passport-section" id="passport-terrain-section">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px;">
                    <h3 style="margin:0;">Рельеф и морфометрия (Copernicus DEM GLO-30)</h3>
                    <a class="passport-neighbor" id="passport-explore-terrain" href="${terrainLink}" style="text-decoration:none;font-weight:700;">🏔️ Исследовать рельеф в 3D</a>
                </div>
                <div class="passport-grid" style="margin-bottom:10px;">
                    <div class="passport-kpi"><div class="passport-kpi-label">Мин. / Макс. высота</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(tm.elev_min_m, 'м'))} / ${escapeHtml(formatPassportVal(tm.elev_max_m, 'м'))}</div><div class="passport-kpi-meta">Перепад ${escapeHtml(formatPassportVal(tm.elev_range_m, 'м'))}</div></div>
                    <div class="passport-kpi"><div class="passport-kpi-label">Средняя / Медиана</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(tm.elev_mean_m, 'м'))} / ${escapeHtml(formatPassportVal(tm.elev_median_m, 'м'))}</div><div class="passport-kpi-meta">${tReg && tReg.elev_mean_m != null ? `Регион: ${escapeHtml(formatPassportVal(tReg.elev_mean_m, 'м'))}` : 'EGM2008'}</div></div>
                    <div class="passport-kpi"><div class="passport-kpi-label">Средний / Мед. уклон</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(tm.slope_mean_deg, '°'))} / ${escapeHtml(formatPassportVal(tm.slope_median_deg, '°'))}</div><div class="passport-kpi-meta">${tReg && tReg.slope_mean_deg != null ? `Регион: ${escapeHtml(formatPassportVal(tReg.slope_mean_deg, '°'))}` : 'Horn 1981'}</div></div>
                    <div class="passport-kpi"><div class="passport-kpi-label">Неоднородность TRI</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(tm.tri_mean_m, 'м'))}</div><div class="passport-kpi-meta">Покрытие DEM: ${escapeHtml(formatPassportVal(tm.dem_coverage_pct, '%'))}</div></div>
                </div>
                ${tSummary.length ? `<ul style="margin:6px 0 12px;padding-left:18px;font-size:12.5px;line-height:1.5;">${tSummary.map((line) => `<li>${escapeHtml(line)}</li>`).join('')}</ul>` : ''}
                <div class="passport-terrain-charts">
                    <div class="passport-terrain-chart-card"><h4>Распределение по высотным интервалам (% площади)</h4><div class="passport-chart-wrap"><canvas id="passport-chart-elev-hist"></canvas></div></div>
                    <div class="passport-terrain-chart-card"><h4>Крутизна склонов (% суши)</h4><div class="passport-chart-wrap"><canvas id="passport-chart-slope-bins"></canvas></div></div>
                    <div class="passport-terrain-chart-card"><h4>Роза экспозиций (% суши, плоские &lt;1°: ${escapeHtml(formatPassportVal(tm.aspect_bins_pct && tm.aspect_bins_pct.flat, '%'))})</h4><div class="passport-chart-wrap"><canvas id="passport-chart-aspect-rose"></canvas></div></div>
                    <div class="passport-terrain-chart-card"><h4>Гипсометрическая кривая</h4><div class="passport-chart-wrap"><canvas id="passport-chart-hypsometric"></canvas></div></div>
                </div>
                <p class="passport-method-note">Источник: Copernicus DEM GLO-30 Public (DSM, EGM2008). Расчёт на 30-м равновеликой сетке Albers; постоянные водоёмы ESA WorldCover 2021 исключены из показателей склонов, экспозиций и TRI. NoData не заменяется нулём.</p>
            </section>` : '';
        const ph = profile && profile.hydrology;
        const hydroBasinRows = ph && ph.basins && ph.basins.length
            ? ph.basins.map((b) => `<tr><td>HYBAS ${escapeHtml(String(b.hybas_id))}</td><td>${escapeHtml(String(b.pfaf_id))}</td><td>${escapeHtml(formatPassportVal(b.area_km2, 'км²'))}</td><td>${escapeHtml(formatPassportVal(b.share_of_municipality_pct, '%'))}</td></tr>`).join('')
            : '';
        const hydroPassportHtml = ph ? `
            <section class="passport-section" id="passport-hydrology-section">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px;">
                    <h3 style="margin:0;">Гидрология (HydroSHEDS v1 · локальный ресурс)</h3>
                    <a class="passport-neighbor" href="/hydrology?region=${encodeURIComponent(window._passportState.regionKey || 'rostov')}" style="text-decoration:none;font-weight:700;">💧 Открыть в Гидрологии</a>
                </div>
                <div class="passport-grid" style="margin-bottom:10px;">
                    <div class="passport-kpi"><div class="passport-kpi-label">Покрытие бассейнами</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(ph.basin_coverage_pct, '%'))}</div><div class="passport-kpi-meta">От площади МО</div></div>
                    <div class="passport-kpi"><div class="passport-kpi-label">Речная сеть HydroRIVERS</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(ph.river_length_km, 'км'))}</div><div class="passport-kpi-meta">В границах МО</div></div>
                    <div class="passport-kpi"><div class="passport-kpi-label">Густота сети в МО</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(ph.river_density_km_per_km2, 'км/км²'))}</div><div class="passport-kpi-meta">Порог ~15″ HydroRIVERS</div></div>
                    <div class="passport-kpi"><div class="passport-kpi-label">Вода WorldCover 2021</div><div class="passport-kpi-val">${escapeHtml(formatPassportVal(ph.watercover_2021_area_km2, 'км²'))}</div><div class="passport-kpi-meta">${ph.watercover_2021_share_pct != null ? `${escapeHtml(formatPassportVal(ph.watercover_2021_share_pct, '%'))} покрова` : 'Отдельный источник 10 м'}</div></div>
                </div>
                ${hydroBasinRows ? `<div class="passport-table-scroll"><table class="passport-class-table"><thead><tr><th>Бассейн</th><th>Pfafstetter</th><th>Площадь в МО</th><th>Доля МО</th></tr></thead><tbody>${hydroBasinRows}</tbody></table></div>` : ''}
                <p class="passport-method-note">${escapeHtml(ph.method || '')}. ${escapeHtml(ph.limitation || '')}.</p>
            </section>` : '';

        body.innerHTML = `<section class="passport-section"><h3>Земной покров · ESA WorldCover 2021</h3>
            ${lc ? `<p class="passport-method-note">Площадь территории: ${escapeHtml(formatPassportVal(profile.land_cover.area_km2, 'км²'))}; валидное покрытие: ${escapeHtml(formatPassportVal(lc.valid_area_km2, 'км²'))}; NoData: ${escapeHtml(formatPassportVal(lc.nodata_km2, 'км²'))}. Доли классов рассчитаны от валидного покрытия.</p>
            <div class="passport-nature-grid"><div class="passport-chart-wrap"><canvas id="passport-chart-land"></canvas></div>
            <div class="passport-table-scroll"><table class="passport-class-table"><thead><tr><th>Класс</th><th>Площадь</th><th>Доля</th></tr></thead><tbody>${classRows}</tbody></table></div></div>`
            : '<p>Загрузка природно-территориальных данных…</p>'}
            <p class="passport-method-note">Версии WorldCover 2020 и 2021 различаются методикой классификации; разницу между ними нельзя считать подтверждённым изменением покрова.</p></section>
            ${terrainHtml}
            ${hydroPassportHtml}
            <section class="passport-section"><h3>Соседние муниципалитеты</h3>
                <div class="passport-neighbors">${neighbors.length ? neighbors.map((n) => `<button type="button" class="passport-neighbor" data-oktmo="${escapeHtml(n.oktmo)}">${escapeHtml(n.name)}</button>`).join('') : 'Нет подтверждённых соседей в наборе.'}</div></section>
            <p class="passport-method-note">Подпись административного центра показана в заголовке. Маркер на мини-карте добавляется только при однозначном соответствии исходной точке.</p>`;
        if (lc && typeof Chart !== 'undefined') {
            const entries = Object.entries(lc.classes || {}).filter(([code, value]) => value && value.area_km2 > 0 && classMeta[code]);
            const chart = new Chart(document.getElementById('passport-chart-land'), { type: 'doughnut',
                data: { labels: entries.map(([code]) => classMeta[code].name),
                    datasets: [{ data: entries.map(([, value]) => value.area_km2), backgroundColor: entries.map(([code]) => classMeta[code].color) }] },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false },
                    tooltip: { callbacks: { label: (ctx) => `${ctx.label}: ${formatPassportVal(ctx.raw, 'км²')}` } } } } });
            window._passportCharts.push(chart);
        }
        if (tm && typeof Chart !== 'undefined') {
            const elevOrder = [
                ['below_0', '<0 м'], ['0_100', '0–100'], ['100_200', '100–200'],
                ['200_500', '200–500'], ['500_1000', '500–1000'], ['1000_2000', '1000–2000'], ['2000_plus', '≥2000 м'],
            ];
            const eb = tm.elevation_bins_pct || {};
            window._passportCharts.push(new Chart(document.getElementById('passport-chart-elev-hist'), {
                type: 'bar',
                data: {
                    labels: elevOrder.map(([, lbl]) => lbl),
                    datasets: [{ label: '%', data: elevOrder.map(([k]) => eb[k] || 0), backgroundColor: '#2563EB', borderRadius: 4 }],
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, max: 100 } } },
            }));

            const slopeOrder = [['0_5', '0–5°'], ['5_15', '5–15°'], ['15_25', '15–25°'], ['25_35', '25–35°'], ['35_plus', '≥35°']];
            const sb = tm.slope_bins_pct || {};
            window._passportCharts.push(new Chart(document.getElementById('passport-chart-slope-bins'), {
                type: 'bar',
                data: {
                    labels: slopeOrder.map(([, lbl]) => lbl),
                    datasets: [{ label: '%', data: slopeOrder.map(([k]) => sb[k] || 0), backgroundColor: ['#10B981', '#FACC15', '#FB923C', '#EF4444', '#7F1D1D'], borderRadius: 4 }],
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, max: 100 } } },
            }));

            const aspOrder = [['N', 'С'], ['NE', 'СВ'], ['E', 'В'], ['SE', 'ЮВ'], ['S', 'Ю'], ['SW', 'ЮЗ'], ['W', 'З'], ['NW', 'СЗ']];
            const ab = tm.aspect_bins_pct || {};
            window._passportCharts.push(new Chart(document.getElementById('passport-chart-aspect-rose'), {
                type: 'radar',
                data: {
                    labels: aspOrder.map(([, lbl]) => lbl),
                    datasets: [{ label: '%', data: aspOrder.map(([k]) => ab[k] || 0), borderColor: '#7C3AED', backgroundColor: 'rgba(124,58,237,0.18)', pointRadius: 3 }],
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { r: { beginAtZero: true } } },
            }));

            const hc = tm.hypsometric_curve || [];
            window._passportCharts.push(new Chart(document.getElementById('passport-chart-hypsometric'), {
                type: 'line',
                data: {
                    labels: hc.map((pt) => `${pt.area_above_pct}%`),
                    datasets: [{ label: 'Высота, м', data: hc.map((pt) => pt.elevation_m), borderColor: '#0284C7', backgroundColor: 'rgba(2,132,199,0.12)', fill: true, tension: 0.25, pointRadius: 2 }],
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
            }));
        }
    } else if (tab === 'sources') {
        const indicatorRows = Object.entries(indMeta).map(([key, item]) => `<tr><td>${escapeHtml(item.name || key)}</td><td>${escapeHtml(item.code || '—')}</td>
            <td>${escapeHtml(item.unit || '—')}</td><td>${escapeHtml((item.years || []).join(', ') || 'Нет данных')}</td>
            <td>${item.coverage_latest ?? 0}/${item.total_territories ?? 0}</td></tr>`).join('');
        body.innerHTML = `<section class="passport-section"><h3>Источники и методология</h3>
            <p>${escapeHtml(meta.attribution || '')} · ${escapeHtml(meta.license || '')}. Версия ${escapeHtml(meta.dataset_version || '')}.</p>
            <p>Площадь рассчитана по границам OpenStreetMap (ODbL 1.0) в равновеликой проекции. Плотность = численность / площадь; естественный прирост = родившиеся − умершие. Пропуски не заменяются нулём и не интерполируются.</p>
            <p>Денежные ряды показаны в номинальных ценах без поправки на инфляцию. Краснодарские исторические ряды отображены на современных границах; для реформированных МО сравнение через 2025 год требует отдельной проверки сопоставимости.</p>
            <div class="passport-table-scroll"><table class="passport-class-table"><thead><tr><th>Показатель</th><th>Код</th><th>Единица</th><th>Годы</th><th>Покрытие в последнем году</th></tr></thead><tbody>${indicatorRows}</tbody></table></div>
            <p>Земной покров: ${escapeHtml(profile && profile.land_cover_metadata && profile.land_cover_metadata.attribution || 'ESA WorldCover, CC BY 4.0')}. Доля класса — от валидного покрытия, отдельно от NoData.</p></section>`;
        if (meta.sirius_limitation) body.insertAdjacentHTML('beforeend', `<p class="passport-method-note">${escapeHtml(meta.sirius_limitation)}</p>`);
    }

    if (footerEl) {
        footerEl.innerHTML = `<strong>Источники:</strong> Росстат / «Если быть точным» · OpenStreetMap · ESA WorldCover. <button type="button" class="passport-footer-link" data-passport-sources>Методика и лицензии</button>`;
    }
}

async function openTerritoryPassport(oktmo8, centerName) {
    const requestSeq = ++window._passportRequestSeq;
    if (window._passportProfileRequest) window._passportProfileRequest.abort();
    const controller = new AbortController();
    window._passportProfileRequest = controller;
    const cleanOktmo = normalizeOktmo8(oktmo8);
    const regionCfg = getPassportRegionConfig(cleanOktmo);
    const canonicalOktmo = canonicalizePassportOktmo(cleanOktmo, regionCfg);
    const rk = regionCfg ? regionCfg.key : '';
    window._passportState = { regionKey: rk, oktmo: canonicalOktmo, center: centerName || '', tab: 'overview' };
    if (canonicalOktmo && rk) {
        sendGeoTelemetry('passport_open', `${rk}:${canonicalOktmo}`);
    }
    const overlay = ensurePassportModalDom();
    overlay.classList.add('open');

    const titleEl = document.getElementById('passport-modal-title');
    const subEl = document.getElementById('passport-modal-subtitle');
    const bodyEl = document.getElementById('passport-modal-body');
    const footerEl = document.getElementById('passport-modal-footer');

    if (!regionCfg) {
        destroyPassportCharts();
        if (titleEl) titleEl.textContent = 'Паспорт территории недоступен';
        if (subEl) subEl.textContent = `ОКТМО: ${cleanOktmo || '—'}`;
        if (bodyEl) bodyEl.innerHTML = '<div class="passport-state-box">Для выбранного региона набор данных географического паспорта пока не подключён.</div>';
        if (footerEl) footerEl.textContent = '';
        return;
    }

    if (!window._passportsCacheByRegion[rk]) {
        destroyPassportCharts();
        if (titleEl) titleEl.textContent = 'Географический паспорт территории';
        if (subEl) subEl.textContent = `ОКТМО: ${canonicalOktmo || '—'}`;
        if (bodyEl) bodyEl.innerHTML = '<div class="passport-state-box">⏳ Загрузка статистических данных паспорта...</div>';
        if (footerEl) footerEl.textContent = '';
    }

    try {
        await loadRegionPassportsData(regionCfg);
        if (requestSeq !== window._passportRequestSeq) return;
        const profileKey = `${rk}:${canonicalOktmo}`;
        // Reopening a passport must see publications and rollbacks made in other sessions.
        delete window._passportProfileCache[profileKey];
        renderActivePassportView();
        const response = await fetch(`/api/passports/${encodeURIComponent(rk)}/${encodeURIComponent(canonicalOktmo)}/profile`, { signal: controller.signal, credentials: 'same-origin' });
        if (!response.ok) throw new Error(`Профиль: HTTP ${response.status}`);
        const profile = await response.json();
        if (requestSeq !== window._passportRequestSeq) return;
        window._passportProfileCache[profileKey] = profile;
        renderActivePassportView();
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        destroyPassportCharts();
        if (bodyEl && !window._passportsCacheByRegion[rk]) {
            bodyEl.innerHTML = `<div class="passport-state-box">⚠️ Не удалось загрузить данные географического паспорта (${escapeHtml(err && err.message ? err.message : 'ошибка сети')}). Вы можете продолжать работу с базовой карточкой района.</div>`;
        }
    }
}

function passportOutlineSvg(geometry) {
    if (!geometry) return '';
    const rings = [];
    const collect = (coords, depth) => {
        if (depth === 0) { rings.push(coords); return; }
        (coords || []).forEach((part) => collect(part, depth - 1));
    };
    collect(geometry.coordinates, geometry.type === 'MultiPolygon' ? 2 : 1);
    const points = rings.flat().filter((p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]));
    if (!points.length) return '';
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
    const minX = xs.reduce((a, b) => Math.min(a, b)), maxX = xs.reduce((a, b) => Math.max(a, b));
    const minY = ys.reduce((a, b) => Math.min(a, b)), maxY = ys.reduce((a, b) => Math.max(a, b));
    const width = Math.max(maxX - minX, 0.0001), height = Math.max(maxY - minY, 0.0001);
    const scale = Math.min(560 / width, 180 / height);
    const offsetX = (600 - width * scale) / 2, offsetY = (220 - height * scale) / 2;
    const paths = rings.map((ring) => ring.map((p, index) => `${index ? 'L' : 'M'}${(offsetX + (p[0] - minX) * scale).toFixed(1)} ${(offsetY + (maxY - p[1]) * scale).toFixed(1)}`).join(' ') + ' Z');
    return `<svg viewBox="0 0 600 220" role="img" aria-label="Контур муниципального образования"><rect width="600" height="220" fill="#EFF6FF"/><path d="${paths.join(' ')}" fill="#BFDBFE" fill-rule="evenodd" stroke="#1D4ED8" stroke-width="2"/></svg>`;
}

function passportSeriesSvg(indicator, unit) {
    const entries = Object.entries(indicator && indicator.series || {}).filter(([, value]) => value != null).sort((a, b) => a[0].localeCompare(b[0]));
    if (entries.length < 2) return '<p>Недостаточно наблюдений для графика.</p>';
    const values = entries.map(([, value]) => Number(value));
    const min = Math.min(...values), max = Math.max(...values), span = Math.max(max - min, 1);
    const paths = [];
    let active = '';
    const allYears = Object.keys(indicator.series).sort();
    allYears.forEach((year, index) => {
        const value = indicator.series[year];
        if (value == null) { if (active) paths.push(active); active = ''; return; }
        const x = 25 + index / Math.max(allYears.length - 1, 1) * 550;
        const y = 145 - (Number(value) - min) / span * 110;
        active += `${active ? ' L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
    });
    if (active) paths.push(active);
    return `<svg viewBox="0 0 600 175" role="img" aria-label="Исторический график"><rect width="600" height="175" fill="#F8FAFC"/>
        <path d="M25 145 H575" stroke="#CBD5E1"/>${paths.map((path) => `<path d="${path}" fill="none" stroke="#1D4ED8" stroke-width="2.5"/>`).join('')}
        <text x="25" y="166" font-size="11" fill="#475569">${entries[0][0]}</text><text x="525" y="166" font-size="11" fill="#475569">${entries[entries.length - 1][0]}</text>
        <text x="25" y="19" font-size="11" fill="#475569">${escapeHtml(formatPassportVal(max, unit))}</text></svg>`;
}

function buildPassportReport(data, territory, profile) {
    const meta = data.metadata || {}, inds = territory.indicators || {}, im = meta.indicators || {};
    const report = document.createElement('article');
    report.className = 'passport-report';
    const year = new Date().toLocaleDateString('ru-RU');
    const land = profile.land_cover && profile.land_cover.years && profile.land_cover.years['2021'];
    const classes = profile.land_cover_metadata && profile.land_cover_metadata.classes || {};
    const landRows = Object.entries(classes).map(([code, item]) => {
        const value = land && land.classes && land.classes[code];
        return `<tr><td>${escapeHtml(item.name)}</td><td>${escapeHtml(formatPassportVal(value && value.area_km2, 'км²'))}</td><td>${escapeHtml(formatPassportVal(value && value.share_pct, '%'))}</td></tr>`;
    }).join('');
    const tm = profile.terrain_morphometry;
    const tSummary = profile.terrain_summary || [];
    const slopeRows = tm && tm.slope_bins_pct
        ? [['0_5', '0–5°'], ['5_15', '5–15°'], ['15_25', '15–25°'], ['25_35', '25–35°'], ['35_plus', '≥35°']]
            .map(([k, lbl]) => `<tr><td>${lbl}</td><td>${escapeHtml(formatPassportVal(tm.slope_bins_pct[k], '%'))}</td></tr>`).join('')
        : '';
    const terrainReportHtml = tm ? `
        <section class="passport-report-break"><h2>Рельеф и морфометрия (Copernicus DEM GLO-30)</h2>
            <p>Высоты (EGM2008): от ${escapeHtml(formatPassportVal(tm.elev_min_m, 'м'))} до ${escapeHtml(formatPassportVal(tm.elev_max_m, 'м'))} (средняя ${escapeHtml(formatPassportVal(tm.elev_mean_m, 'м'))}, медиана ${escapeHtml(formatPassportVal(tm.elev_median_m, 'м'))}, перепад ${escapeHtml(formatPassportVal(tm.elev_range_m, 'м'))}).</p>
            <p>Средний уклон: ${escapeHtml(formatPassportVal(tm.slope_mean_deg, '°'))} (медиана ${escapeHtml(formatPassportVal(tm.slope_median_deg, '°'))}); средний TRI: ${escapeHtml(formatPassportVal(tm.tri_mean_m, 'м'))}; покрытие DEM: ${escapeHtml(formatPassportVal(tm.dem_coverage_pct, '%'))}.</p>
            ${tSummary.length ? `<ul>${tSummary.map((s) => `<li>${escapeHtml(s)}</li>`).join('')}</ul>` : ''}
            ${slopeRows ? `<table><thead><tr><th>Категория крутизны склонов</th><th>Доля площади суши</th></tr></thead><tbody>${slopeRows}</tbody></table>` : ''}
        </section>` : '';
    const ph = profile.hydrology;
    const hydroReportRows = ph && ph.basins && ph.basins.length
        ? ph.basins.map((b) => `<tr><td>HYBAS ${escapeHtml(String(b.hybas_id))}</td><td>${escapeHtml(String(b.pfaf_id))}</td><td>${escapeHtml(formatPassportVal(b.area_km2, 'км²'))}</td><td>${escapeHtml(formatPassportVal(b.share_of_municipality_pct, '%'))}</td></tr>`).join('')
        : '';
    const hydroReportHtml = ph ? `
        <section class="passport-report-break"><h2>Гидрология (HydroSHEDS v1 · локальный ресурс)</h2>
            <p>Покрытие бассейнами HydroBASINS ур. 6: ${escapeHtml(formatPassportVal(ph.basin_coverage_pct, '%'))}; длина сети HydroRIVERS в МО: ${escapeHtml(formatPassportVal(ph.river_length_km, 'км'))}; густота: ${escapeHtml(formatPassportVal(ph.river_density_km_per_km2, 'км/км²'))}.</p>
            <p>Водные объекты ESA WorldCover 2021: ${escapeHtml(formatPassportVal(ph.watercover_2021_area_km2, 'км²'))} (${escapeHtml(formatPassportVal(ph.watercover_2021_share_pct, '%'))}).</p>
            ${hydroReportRows ? `<table><thead><tr><th>Бассейн</th><th>Pfafstetter</th><th>Площадь в МО</th><th>Доля МО</th></tr></thead><tbody>${hydroReportRows}</tbody></table>` : ''}
            <p>${escapeHtml(ph.method || '')}. ${escapeHtml(ph.limitation || '')}. Источник: HydroSHEDS v1 © World Wildlife Fund, Inc.</p>
        </section>` : '';
    report.innerHTML = `<header><strong>GeoAtlas / ЮФУ</strong><span>Географический паспорт · ${escapeHtml(year)}</span></header>
        <h1>${escapeHtml(territory.name)}</h1><p>${escapeHtml(meta.region)} · ${escapeHtml(territory.type)} · ОКТМО ${escapeHtml(territory.oktmo)}</p>
        <div class="passport-report-map">${passportOutlineSvg(profile.feature && profile.feature.geojson)}</div>
        <p>Административный центр: ${escapeHtml(profile.feature && profile.feature.center || 'Нет подтверждённых данных')} · Площадь: ${escapeHtml(formatPassportVal(territory.area_km2, 'км²'))}</p>
        <div class="passport-report-kpis">
            ${buildPassportKpiCard('Население', inds.population_avg, im.population_avg)}
            ${buildPassportKpiCard('Плотность населения', inds.population_density, im.population_density)}
            ${buildPassportKpiCard('Среднемесячная зарплата', inds.average_wage, im.average_wage, 'номинальная')}
            ${buildPassportKpiCard('Инвестиции на душу', inds.investments_per_capita, im.investments_per_capita)}
            ${buildPassportKpiCard('Естественный прирост (убыль)', inds.natural_growth, im.natural_growth, '', true)}
        </div><section><h2>Краткая характеристика</h2>${passportSummary(data, territory, profile)}</section>
        <section class="passport-report-break"><h2>Демография</h2>${passportSeriesSvg(inds.population_avg, 'чел.')}
            <p>Родившиеся: ${escapeHtml(formatPassportVal(inds.births && inds.births.latest_value, 'чел.'))}; умершие: ${escapeHtml(formatPassportVal(inds.deaths && inds.deaths.latest_value, 'чел.'))}; миграционный прирост/убыль: ${escapeHtml(formatPassportVal(inds.migration_growth && inds.migration_growth.latest_value, 'чел.', true))}. Годы наблюдений указаны в данных каждого показателя.</p></section>
        <section><h2>Экономика</h2>${passportComparisonHtml('Зарплата', data, territory, 'average_wage', '₽')}
            ${passportComparisonHtml('Инвестиции на душу', data, territory, 'investments_per_capita', '₽')}
            ${passportSeriesSvg(inds.average_wage, '₽')}<p>Денежные ряды в номинальных ценах; инфляция не учтена.</p></section>
        <section class="passport-report-break"><h2>Инфраструктура и территория</h2>
            <p>Ввод жилья: ${escapeHtml(formatPassportVal(inds.housing_commissioned && inds.housing_commissioned.latest_value, 'м²'))}; мест в дошкольных организациях: ${escapeHtml(formatPassportVal(inds.preschool_places && inds.preschool_places.latest_value, 'ед.'))}; воспитанников: ${escapeHtml(formatPassportVal(inds.preschool_pupils && inds.preschool_pupils.latest_value, 'чел.'))}.</p>
            ${passportSeriesSvg(inds.housing_commissioned, 'м²')}
            <h2>ESA WorldCover 2021</h2><p>Валидное покрытие: ${escapeHtml(formatPassportVal(land && land.valid_area_km2, 'км²'))}; NoData: ${escapeHtml(formatPassportVal(land && land.nodata_km2, 'км²'))}. Доли от валидного покрытия.</p>
            <table><thead><tr><th>Класс</th><th>Площадь</th><th>Доля</th></tr></thead><tbody>${landRows}</tbody></table>
            <p>Соседние МО: ${escapeHtml((profile.neighbors || []).map((n) => n.name).join(', ') || 'Нет данных')}.</p></section>
        ${terrainReportHtml}
        ${hydroReportHtml}
        <section><h2>Источники и методология</h2><p>${escapeHtml(meta.attribution || '')} · ${escapeHtml(meta.license || '')}, ${escapeHtml(meta.dataset_version || '')}.</p>
            <p>Границы: OpenStreetMap, ODbL 1.0. Земной покров: ${escapeHtml(profile.land_cover_metadata && profile.land_cover_metadata.attribution || 'ESA WorldCover')}.</p>
            <p>Плотность = население / площадь; естественный прирост = родившиеся − умершие. Пропуски не интерполируются. Средние сравнения — простое среднее по доступным муниципалитетам того же года, а не официальное значение региона. Версии WorldCover 2020/2021 методологически различаются.</p>
            ${meta.sirius_limitation ? `<p>${escapeHtml(meta.sirius_limitation)}</p>` : ''}</section>`;
    return report;
}

async function rasterizePassportReportGraphics(report) {
    for (const svg of report.querySelectorAll('svg')) {
        const image = new Image();
        const source = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(svg));
        await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = reject; image.src = source; });
        const canvas = document.createElement('canvas');
        canvas.width = svg.viewBox.baseVal.width * 2;
        canvas.height = svg.viewBox.baseVal.height * 2;
        canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
        const raster = document.createElement('img');
        raster.src = canvas.toDataURL('image/png');
        raster.alt = svg.getAttribute('aria-label') || 'Инфографика';
        svg.replaceWith(raster);
    }
}

async function exportTerritoryPassportPdf() {
    const { regionKey, oktmo } = window._passportState;
    const data = window._passportsCacheByRegion[regionKey], profile = window._passportProfileCache[`${regionKey}:${oktmo}`];
    const territory = data && data.territories && data.territories[oktmo];
    if (!territory || !profile) { alert('Дождитесь загрузки данных паспорта и карты.'); return; }
    const button = document.getElementById('passport-pdf-btn');
    button.disabled = true;
    button.textContent = 'Создание PDF…';
    let report;
    try {
        if (typeof html2pdf === 'undefined') {
            await new Promise((resolve, reject) => {
                const script = document.createElement('script');
                script.src = 'https://cdnjs.cloudflare.com/ajax/libs/html2pdf.js/0.10.1/html2pdf.bundle.min.js';
                script.onload = resolve; script.onerror = reject; document.head.appendChild(script);
            });
        }
        report = buildPassportReport(data, territory, profile);
        document.body.appendChild(report);
        await rasterizePassportReportGraphics(report);
        const worker = html2pdf().set({ margin: [9, 9, 12, 9], filename: `GeoAtlas_${regionKey}_${oktmo}.pdf`,
            image: { type: 'jpeg', quality: 0.94 }, html2canvas: { scale: 2, backgroundColor: '#ffffff' },
            jsPDF: { unit: 'mm', format: 'a4', orientation: 'portrait' }, pagebreak: { mode: ['css', 'legacy'] } }).from(report).toPdf();
        await worker.get('pdf').then((pdf) => {
            const count = pdf.internal.getNumberOfPages();
            for (let page = 1; page <= count; page++) {
                pdf.setPage(page); pdf.setFontSize(9); pdf.setTextColor(100);
                pdf.text(`${page} / ${count}`, 191, 289, { align: 'right' });
            }
        });
        await worker.save();
    } catch (error) {
        alert('Не удалось создать PDF: ' + (error && error.message || 'ошибка экспорта'));
    } finally {
        if (report) report.remove();
        button.disabled = false;
        button.textContent = 'Скачать PDF';
    }
}

window.openTerritoryPassport = openTerritoryPassport;
window.closeTerritoryPassport = closeTerritoryPassport;
