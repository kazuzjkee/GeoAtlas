"""Tests for server, db and auth_service module exports."""
import sys
sys.path.insert(0, r"C:\Users\nevex\Desktop\Desktop\Diplom_project")


def test_server_module_exports():
    """Test that server module has expected exports."""
    import server
    assert hasattr(server, 'app'), "server should have 'app' attribute"
    print("✓ server.app exists")


def test_db_module_exports():
    """Test that db module has expected exports."""
    from db import init_db
    assert callable(init_db), "init_db should be callable"

    from db import create_user_session
    assert callable(create_user_session), "create_user_session should be callable"

    print("✓ db.init_db exists")
    print("✓ db.create_user_session exists")


def test_auth_service_exports():
    """Test that auth_service module has expected exports."""
    from auth_service import verify_password
    assert callable(verify_password), "verify_password should be callable"

    from auth_service import hash_password
    assert callable(hash_password), "hash_password should be callable"

    print("✓ auth_service.verify_password exists")
    print("✓ auth_service.hash_password exists")


def test_db_has_init():
    """Test that db module has init_db function."""
    from db import init_db
    assert callable(init_db)
    print("✓ db.init_db is available for migrations")
