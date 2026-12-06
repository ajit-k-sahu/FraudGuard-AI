"""
Regression Tests for Permanent Analyst Demo Credential Removal.

Verifies:
1. Seed data execution does not create the permanent analyst account (analyst@bank.com).
2. The one-click recruiter demo still works seamlessly.
3. Each recruiter demo launch creates an independent, isolated temporary account.
4. Demo expiration and cleanup still purge expired sessions correctly.
5. Existing administrator authentication remains fully functional.
6. Existing users and transaction records are not deleted by seeding or demo cleanup.
"""

from datetime import datetime, timezone, timedelta
import pytest
from app.extensions import db
from app.models import User, Transaction, FraudAlert, utc_now
from app.services.demo_service import DemoService
from app.services.prediction_service import PredictionService
from scripts.seed_demo_data import seed_database


@pytest.fixture(autouse=True)
def setup_baseline_data(app):
    """Ensures baseline demo data is seeded using seed_database() without creating permanent analyst."""
    seed_database(app=app)


def test_seed_data_does_not_create_permanent_analyst(app):
    """Verify that running the seed database script does not create analyst@bank.com."""
    with app.app_context():
        # Confirm analyst@bank.com was not created by seed_database
        assert User.query.filter_by(email='analyst@bank.com').first() is None


def test_one_click_recruiter_demo_works(app, client):
    """Verify that the one-click recruiter demo login creates an ephemeral account and redirects to dashboard."""
    res = client.post('/auth/demo-login', follow_redirects=True)
    assert res.status_code == 200
    assert "Executive Overview" in res.get_data(as_text=True) or "Dashboard" in res.get_data(as_text=True)

    with app.app_context():
        ephemeral_user = User.query.filter_by(is_ephemeral=True).first()
        assert ephemeral_user is not None
        assert ephemeral_user.is_expired is False
        assert ephemeral_user.transactions.count() > 0


def test_each_recruiter_demo_launch_creates_independent_account(app):
    """Verify each recruiter demo launch creates an isolated, independent account with unique data."""
    with app.app_context():
        user1 = DemoService.create_ephemeral_demo_user()
        user2 = DemoService.create_ephemeral_demo_user()

        assert user1.id != user2.id
        assert user1.email != user2.email

        # Ensure transaction sets are completely isolated
        txns1 = [t.transaction_ref for t in user1.transactions.all()]
        txns2 = [t.transaction_ref for t in user2.transactions.all()]
        assert len(txns1) > 0
        assert len(txns2) > 0
        assert set(txns1).isdisjoint(set(txns2))


def test_demo_expiration_and_cleanup_still_work(app):
    """Verify demo expiration blocks access after 2 hours and cleanup purges expired accounts."""
    with app.app_context():
        demo_user = DemoService.create_ephemeral_demo_user()
        demo_id = demo_user.id

        # Artificially age the demo account beyond 2 hours
        demo_user.created_at = utc_now() - timedelta(hours=3)
        db.session.commit()

        # Check expiration logic
        expired_user = db.session.get(User, demo_id)
        assert expired_user.is_expired is True
        assert expired_user.is_active is False

        # Run cleanup
        deleted = DemoService.cleanup_expired_demo_sessions(max_age_hours=2)
        assert deleted >= 1
        assert db.session.get(User, demo_id) is None


def test_existing_administrator_authentication_remains_functional(app):
    """Verify existing administrator account credentials and routes remain fully operational."""
    client = app.test_client()
    login_res = client.post('/auth/login', data={
        'email': 'admin@test.com',
        'password': 'AdminPass123!'
    }, follow_redirects=True)
    assert login_res.status_code == 200

    # Ensure admin can access protected admin command center
    admin_res = client.get('/admin/')
    assert admin_res.status_code == 200

    # Ensure admin can access audit logs
    logs_res = client.get('/admin/audit-logs')
    assert logs_res.status_code == 200


def test_existing_users_and_transactions_not_deleted(app):
    """Verify existing regular non-ephemeral users and transactions are never deleted by cleanup or seeding."""
    with app.app_context():
        # Create a standard non-ephemeral user
        regular_user = User(
            name='Regular Staff Member',
            email='regular_staff@test.com',
            role='user',
            is_active_account=True,
            is_ephemeral=False
        )
        regular_user.set_password('StaffPassword123!')
        db.session.add(regular_user)
        db.session.commit()

        # Create a non-demo transaction for this user
        txn = Transaction(
            transaction_ref='TXN-STAFF-001',
            user_id=regular_user.id,
            amount=250.0,
            transaction_type='Payment',
            sender_account='ACC-111',
            receiver_account='ACC-222',
            channel='Web Browser',
            is_demo=False
        )
        db.session.add(txn)
        db.session.commit()
        reg_id = regular_user.id
        txn_id = txn.id

        # Run demo cleanup and seed script
        DemoService.cleanup_expired_demo_sessions(max_age_hours=2)
        seed_database(app=app)

        # Verify regular user and transaction are untouched
        user_check = db.session.get(User, reg_id)
        assert user_check is not None
        assert user_check.email == 'regular_staff@test.com'
        txn_check = db.session.get(Transaction, txn_id)
        assert txn_check is not None
        assert txn_check.amount == 250.0
