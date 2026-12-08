"""
Transaction Management and Prediction View Test Suite.
Tests transaction submission, history search/filtering, detail view security, and CSV export.
"""

import pytest
from app.models import Transaction, Prediction, User
from app.extensions import db

def test_analyze_page_get(analyst_client):
    res = analyst_client.get('/transactions/analyze')
    assert res.status_code == 200
    assert b'AI Transaction Analysis' in res.data or b'Analyze Transaction' in res.data
    assert b'Transaction Amount' in res.data

def test_analyze_page_submission_legitimate(analyst_client, app):
    res = analyst_client.post('/transactions/analyze', data={
        'amount': '45.00',
        'transaction_type': 'Purchase',
        'sender_account': 'C1122334455',
        'receiver_account': 'M9988776655',
        'channel': 'POS',
        'location': 'Domestic',
        'device': 'Mobile App (Recognized)',
        'frequency_24h': '1',
        'account_age_days': '400',
        'previous_amount': '50.00'
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'Prediction Result' in res.data or b'Calculated Fraud Probability' in res.data
    assert b'LOW' in res.data or b'Low' in res.data

    with app.app_context():
        txn = Transaction.query.filter_by(sender_account='C1122334455').first()
        assert txn is not None
        assert txn.prediction is not None
        assert txn.prediction.risk_level in ['Low', 'Medium', 'High']

def test_analyze_page_submission_high_risk(analyst_client, app):
    res = analyst_client.post('/transactions/analyze', data={
        'amount': '85000.00',
        'transaction_type': 'Transfer',
        'sender_account': 'C9900112233',
        'receiver_account': 'C4433221100',
        'channel': 'Internet Banking',
        'location': 'International (High-Risk)',
        'device': 'Unknown / New Device',
        'frequency_24h': '12',
        'account_age_days': '2',
        'previous_amount': '10.00'
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'Prediction Result' in res.data or b'High' in res.data or b'Critical' in res.data

def test_history_filtering_and_search(analyst_client):
    res_all = analyst_client.get('/transactions/history')
    assert res_all.status_code == 200
    assert b'Transaction Ref' in res_all.data

    # Filter by transaction type
    res_filtered = analyst_client.get('/transactions/history?type=Payment')
    assert res_filtered.status_code == 200

    # Filter by risk level
    res_risk = analyst_client.get('/transactions/history?risk=Low')
    assert res_risk.status_code == 200

def test_transaction_detail_access_control(app):
    with app.app_context():
        analyst = User.query.filter_by(email='analyst@test.com').first()
        admin = User.query.filter_by(email='admin@test.com').first()
        analyst_txn = Transaction.query.filter_by(user_id=analyst.id).first()
        txn_id = analyst_txn.id

    # 1. Analyst owner can view their own transaction
    c1 = app.test_client()
    c1.post('/auth/login', data={'email': 'analyst@test.com', 'password': 'AnalystPass123!'}, follow_redirects=True)
    res_owner = c1.get(f'/transactions/{txn_id}')
    assert res_owner.status_code == 200
    assert b'Transaction Information' in res_owner.data or b'Transaction Detail' in res_owner.data
    c1.get('/auth/logout', follow_redirects=True)

    # 2. Admin can view the transaction
    c_admin = app.test_client()
    c_admin.post('/auth/login', data={'email': 'admin@test.com', 'password': 'AdminPass123!'}, follow_redirects=True)
    res_admin = c_admin.get(f'/transactions/{txn_id}')
    assert res_admin.status_code == 200
    c_admin.get('/auth/logout', follow_redirects=True)

def test_transaction_csv_export(analyst_client):
    res = analyst_client.get('/transactions/export')
    assert res.status_code == 200
    assert res.mimetype == 'text/csv'
    csv_text = res.data.decode('utf-8')
    assert 'Transaction Ref' in csv_text or 'Transaction ID' in csv_text or 'Amount' in csv_text


def test_analyze_page_renders_optional_origin_balance_fields(analyst_client):
    res = analyst_client.get('/transactions/analyze')
    assert res.status_code == 200
    assert b'name="old_balance_orig"' in res.data
    assert b'name="new_balance_orig"' in res.data
    assert b'Origin Pre-Transaction Balance' in res.data
    assert b'Origin Post-Transaction Balance' in res.data


def test_analyze_omitted_and_blank_origin_balances_preserve_fallback(analyst_client, app):
    # Blank strings behave identically to omitting the optional balance fields
    res = analyst_client.post('/transactions/analyze', data={
        'amount': '200.00',
        'transaction_type': 'Payment',
        'sender_account': 'ACC-BAL-OMIT-1',
        'receiver_account': 'MERCH-BAL-1',
        'channel': 'Mobile Banking',
        'location': 'Domestic',
        'device': 'Mobile App (Recognized)',
        'frequency_24h': '2',
        'account_age_days': '365',
        'previous_amount': '180.00',
        'old_balance_orig': '',
        'new_balance_orig': '',
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'Prediction Result' in res.data

    with app.app_context():
        txn = Transaction.query.filter_by(sender_account='ACC-BAL-OMIT-1').first()
        assert txn is not None
        assert txn.old_balance_orig == pytest.approx(300.00)
        assert txn.new_balance_orig == pytest.approx(100.00)


def test_analyze_supplied_origin_balances_ml_persistence_and_explanations(analyst_client, app, monkeypatch):
    from app.services.ml_service import MLService

    ml_instance = MLService.get_instance()
    real_pipeline = ml_instance.pipeline
    seen_frames = []

    class PipelineSpy:
        def predict_proba(self, df):
            seen_frames.append(df.copy())
            return real_pipeline.predict_proba(df)

    monkeypatch.setattr(ml_instance, 'pipeline', PipelineSpy())

    # 1. Supplied drained balance triggers >90% depletion explanation and persists exact values
    res_drain = analyst_client.post('/transactions/analyze', data={
        'amount': '42500.00',
        'transaction_type': 'Transfer',
        'sender_account': 'ACC-BAL-DRAIN-1',
        'receiver_account': 'ACC-MULE-1',
        'channel': 'Internet Banking',
        'location': 'Domestic',
        'device': 'Web Browser (Recognized)',
        'frequency_24h': '2',
        'account_age_days': '300',
        'previous_amount': '10000.00',
        'old_balance_orig': '42500.00',
        'new_balance_orig': '0.00',
    }, follow_redirects=True)
    assert res_drain.status_code == 200
    assert b'Prediction Result' in res_drain.data

    # 2. Same transfer with large remaining balance does NOT trigger balance depletion
    res_funded = analyst_client.post('/transactions/analyze', data={
        'amount': '42500.00',
        'transaction_type': 'Transfer',
        'sender_account': 'ACC-BAL-FUND-1',
        'receiver_account': 'ACC-MULE-2',
        'channel': 'Internet Banking',
        'location': 'Domestic',
        'device': 'Web Browser (Recognized)',
        'frequency_24h': '2',
        'account_age_days': '300',
        'previous_amount': '10000.00',
        'old_balance_orig': '250000.00',
        'new_balance_orig': '207500.00',
    }, follow_redirects=True)
    assert res_funded.status_code == 200

    assert len(seen_frames) == 2
    assert float(seen_frames[0]['old_balance_orig'].iloc[0]) == pytest.approx(42500.00)
    assert float(seen_frames[0]['new_balance_orig'].iloc[0]) == pytest.approx(0.00)
    assert float(seen_frames[1]['old_balance_orig'].iloc[0]) == pytest.approx(250000.00)
    assert float(seen_frames[1]['new_balance_orig'].iloc[0]) == pytest.approx(207500.00)

    with app.app_context():
        txn_drain = Transaction.query.filter_by(sender_account='ACC-BAL-DRAIN-1').first()
        txn_funded = Transaction.query.filter_by(sender_account='ACC-BAL-FUND-1').first()
        assert txn_drain is not None and txn_funded is not None
        assert txn_drain.old_balance_orig == pytest.approx(42500.00)
        assert txn_drain.new_balance_orig == pytest.approx(0.00)
        assert txn_funded.old_balance_orig == pytest.approx(250000.00)
        assert txn_funded.new_balance_orig == pytest.approx(207500.00)

        drain_explanations = txn_drain.prediction.get_explanations()
        funded_explanations = txn_funded.prediction.get_explanations()
        assert any('balance depletion' in exp.lower() for exp in drain_explanations)
        assert not any('balance depletion' in exp.lower() for exp in funded_explanations)


def test_analyze_partial_and_zero_origin_balances(analyst_client, app):
    # Supplying old_balance_orig only derives new_balance_orig as max(0, old - amount)
    res_partial = analyst_client.post('/transactions/analyze', data={
        'amount': '4800.00',
        'transaction_type': 'Cash Withdrawal',
        'sender_account': 'ACC-BAL-PART-1',
        'receiver_account': 'ATM-SELF-1',
        'channel': 'ATM',
        'location': 'Domestic',
        'device': 'ATM Terminal',
        'frequency_24h': '1',
        'account_age_days': '400',
        'previous_amount': '500.00',
        'old_balance_orig': '5000.00',
        'new_balance_orig': '',
    }, follow_redirects=True)
    assert res_partial.status_code == 200

    # Explicit 0.00 old_balance_orig must be preserved rather than replaced by amount * 1.5
    res_zero = analyst_client.post('/transactions/analyze', data={
        'amount': '100.00',
        'transaction_type': 'Deposit',
        'sender_account': 'ACC-BAL-ZERO-1',
        'receiver_account': 'ACC-DEST-ZERO-1',
        'channel': 'Mobile Banking',
        'location': 'Domestic',
        'device': 'Mobile App (Recognized)',
        'frequency_24h': '1',
        'account_age_days': '400',
        'previous_amount': '100.00',
        'old_balance_orig': '0.00',
        'new_balance_orig': '0.00',
    }, follow_redirects=True)
    assert res_zero.status_code == 200

    with app.app_context():
        txn_partial = Transaction.query.filter_by(sender_account='ACC-BAL-PART-1').first()
        txn_zero = Transaction.query.filter_by(sender_account='ACC-BAL-ZERO-1').first()
        assert txn_partial is not None
        assert txn_partial.old_balance_orig == pytest.approx(5000.00)
        assert txn_partial.new_balance_orig == pytest.approx(200.00)
        assert any('balance depletion' in exp.lower() for exp in txn_partial.prediction.get_explanations())

        assert txn_zero is not None
        assert txn_zero.old_balance_orig == pytest.approx(0.00)
        assert txn_zero.new_balance_orig == pytest.approx(0.00)


def test_analyze_invalid_origin_balances_rejected(analyst_client, app):
    with app.app_context():
        count_before = Transaction.query.count()

    base_data = {
        'amount': '150.00',
        'transaction_type': 'Payment',
        'sender_account': 'ACC-BAL-INV-1',
        'receiver_account': 'MERCH-INV-1',
        'channel': 'Mobile Banking',
        'location': 'Domestic',
        'device': 'Mobile App (Recognized)',
        'frequency_24h': '1',
        'account_age_days': '365',
        'previous_amount': '100.00',
    }

    for invalid_old, invalid_new in [
        ('-50.00', '100.00'),
        ('250.00', '-10.00'),
        ('nan', '0.00'),
        ('inf', '0.00'),
        ('not-a-number', '0.00'),
    ]:
        res = analyst_client.post('/transactions/analyze', data={
            **base_data,
            'old_balance_orig': invalid_old,
            'new_balance_orig': invalid_new,
        }, follow_redirects=True)
        assert res.status_code == 200
        assert b'invalid-feedback' in res.data

    with app.app_context():
        assert Transaction.query.count() == count_before
