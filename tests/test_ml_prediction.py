"""
Machine Learning Model Service and Prediction Engine Test Suite.
Validates model artifact integrity, column transformers, probability calibration, and explainability.
"""

import pytest
import os
from app.services.ml_service import MLService
from app.services.prediction_service import PredictionService
from app.utils.validators import (
    VALID_TRANSACTION_TYPES,
    VALID_CHANNELS,
    VALID_LOCATIONS,
    VALID_DEVICES,
    LOCATION_ALIASES,
    DEVICE_ALIASES,
)

def test_ml_service_singleton_and_artifacts(app):
    ml1 = MLService.get_instance()
    ml2 = MLService.get_instance()
    assert ml1 is ml2
    assert ml1.is_ready() is True

    metadata = ml1.get_metadata()
    assert metadata is not None
    assert 'selected_model' in metadata
    assert 'all_models_evaluation' in metadata
    assert metadata['all_models_evaluation']['Random Forest']['roc_auc'] > 0.80

    features = ml1.get_feature_importances()
    assert isinstance(features, dict)
    assert len(features) > 0

def test_prediction_low_risk_retail_transaction(app):
    with app.app_context():
        low_risk_data = {
            'amount': 25.50,
            'transaction_type': 'Purchase',
            'sender_account': 'C1000000001',
            'receiver_account': 'M2000000001',
            'channel': 'POS',
            'location': 'Domestic',
            'device': 'Mobile App (Recognized)',
            'frequency_24h': 1,
            'account_age_days': 650,
            'previous_amount': 28.00,
            'old_balance_orig': 5000.0,
            'new_balance_orig': 4974.50
        }
        txn, pred, alert = PredictionService.predict_transaction(low_risk_data, auto_commit=False)
        assert txn is not None
        assert pred is not None
        assert pred.fraud_probability < 0.30
        assert pred.risk_level == 'Low'
        assert pred.is_fraud_predicted is False
        assert alert is None

def test_prediction_high_risk_account_takeover(app):
    with app.app_context():
        high_risk_data = {
            'amount': 95000.00,
            'transaction_type': 'Transfer',
            'sender_account': 'C9999999999',
            'receiver_account': 'C8888888888',
            'channel': 'Internet Banking',
            'location': 'International (High-Risk)',
            'device': 'Unknown / New Device',
            'frequency_24h': 15,
            'account_age_days': 2,
            'previous_amount': 15.00,
            'old_balance_orig': 95000.0,
            'new_balance_orig': 0.0
        }
        txn, pred, alert = PredictionService.predict_transaction(high_risk_data, auto_commit=False)
        assert txn is not None
        assert pred is not None
        assert pred.fraud_probability >= 0.70
        assert pred.risk_level == 'High'
        assert pred.is_fraud_predicted is True
        assert alert is not None
        assert alert.severity in ['High', 'Critical']

def test_explainability_and_recommended_actions(app):
    with app.app_context():
        suspicious_data = {
            'amount': 12000.00,
            'transaction_type': 'Transfer',
            'sender_account': 'C5555555555',
            'receiver_account': 'C6666666666',
            'channel': 'Mobile Banking',
            'location': 'International (High-Risk)',
            'device': 'Unknown / New Device',
            'frequency_24h': 8,
            'account_age_days': 15,
            'previous_amount': 200.00
        }
        txn, pred, _ = PredictionService.predict_transaction(suspicious_data, auto_commit=False)
        explanations = pred.get_explanations()
        assert isinstance(explanations, list)
        assert len(explanations) > 0
        assert pred.recommended_action != ''


def test_trained_onehotencoder_categories_match_validators(app):
    """Canonical validator whitelists must exactly match the serialized OneHotEncoder categories."""
    pipeline = MLService.get_instance().pipeline
    ohe = pipeline.named_steps['preprocessor'].named_transformers_['cat'].named_steps['onehot']
    cats = [set(c) for c in ohe.categories_]

    assert cats[0] == VALID_TRANSACTION_TYPES
    assert cats[1] == VALID_CHANNELS
    assert cats[2] == VALID_LOCATIONS
    assert cats[3] == VALID_DEVICES


def test_alias_and_canonical_categories_produce_identical_predictions_and_explanations(app):
    """Every supported location/device alias must yield identical probabilities and explanations to its canonical value."""
    base_payload = {
        'amount': 1500.00,
        'transaction_type': 'Transfer',
        'sender_account': 'C1000000111',
        'receiver_account': 'C2000000222',
        'channel': 'Internet Banking',
        'frequency_24h': 4,
        'account_age_days': 180,
        'previous_amount': 500.00,
        'old_balance_orig': 2250.00,
        'new_balance_orig': 750.00,
    }

    with app.app_context():
        for alias_loc, canonical_loc in LOCATION_ALIASES.items():
            p_alias = {**base_payload, 'location': alias_loc, 'device': 'New / Unrecognized Device'}
            p_canon = {**base_payload, 'location': canonical_loc, 'device': 'New / Unrecognized Device'}

            txn_a, pred_a, _ = PredictionService.predict_transaction(p_alias, auto_commit=False)
            txn_c, pred_c, _ = PredictionService.predict_transaction(p_canon, auto_commit=False)

            assert txn_a.location == canonical_loc
            assert pred_a.fraud_probability == pytest.approx(pred_c.fraud_probability)
            assert pred_a.risk_level == pred_c.risk_level
            assert pred_a.recommended_action == pred_c.recommended_action
            assert pred_a.get_explanations() == pred_c.get_explanations()

        for alias_dev, canonical_dev in DEVICE_ALIASES.items():
            p_alias = {**base_payload, 'location': 'Cross-Border (Unusual)', 'device': alias_dev}
            p_canon = {**base_payload, 'location': 'Cross-Border (Unusual)', 'device': canonical_dev}

            txn_a, pred_a, _ = PredictionService.predict_transaction(p_alias, auto_commit=False)
            txn_c, pred_c, _ = PredictionService.predict_transaction(p_canon, auto_commit=False)

            assert txn_a.device == canonical_dev
            assert pred_a.fraud_probability == pytest.approx(pred_c.fraud_probability)
            assert pred_a.risk_level == pred_c.risk_level
            assert pred_a.recommended_action == pred_c.recommended_action
            assert pred_a.get_explanations() == pred_c.get_explanations()


def test_generate_explanations_handles_unvalidated_alias_inputs():
    """PredictionService.generate_explanations defensively normalizes alias inputs when called directly."""
    canonical_payload = {
        'amount': 5000.0,
        'previous_amount': 100.0,
        'frequency_24h': 10,
        'account_age_days': 10,
        'location': 'Cross-Border (Unusual)',
        'device': 'New / Unrecognized Device',
        'transaction_type': 'Transfer',
    }
    alias_payload = {
        **canonical_payload,
        'location': 'International (High-Risk)',
        'device': 'Unknown / New Device',
    }

    assert (
        PredictionService.generate_explanations(alias_payload, 0.90, 'High')
        == PredictionService.generate_explanations(canonical_payload, 0.90, 'High')
    )


def _mock_pipeline_probability(monkeypatch, prob_value):
    """Installs a temporary pipeline stub returning an exact fraud probability."""
    import numpy as np
    ml_instance = MLService.get_instance()

    class StubPipeline:
        def predict_proba(self, df_input):
            return np.array([[1.0 - prob_value, prob_value]], dtype=float)

    monkeypatch.setattr(ml_instance, 'pipeline', StubPipeline())


@pytest.mark.parametrize(
    'prob,expected_risk,expected_fraud,expected_alert_severity',
    [
        (0.2999, 'Low', False, None),
        (0.30, 'Medium', False, 'Medium'),
        (0.50, 'Medium', False, 'Medium'),
        (0.6999, 'Medium', False, 'Medium'),
        (0.70, 'High', True, 'Critical'),
        (0.95, 'High', True, 'Critical'),
    ],
)
def test_risk_and_fraud_threshold_boundaries(
    app, monkeypatch, prob, expected_risk, expected_fraud, expected_alert_severity
):
    """Default risk tiers (0.30 / 0.70) and is_fraud_predicted must align at every boundary."""
    _mock_pipeline_probability(monkeypatch, prob)
    payload = {
        'amount': 250.0,
        'transaction_type': 'Transfer',
        'channel': 'Mobile Banking',
        'location': 'Domestic',
        'device': 'Mobile App (Recognized)',
        'frequency_24h': 2,
        'account_age_days': 365,
        'previous_amount': 200.0,
    }

    with app.app_context():
        _, pred, alert = PredictionService.predict_transaction(payload, auto_commit=False)
        assert pred.fraud_probability == pytest.approx(prob)
        assert pred.risk_level == expected_risk
        assert pred.is_fraud_predicted is expected_fraud
        if expected_alert_severity is None:
            assert alert is None
        else:
            assert alert is not None
            assert alert.severity == expected_alert_severity


def test_custom_risk_thresholds_control_is_fraud_and_risk_tiers(app, monkeypatch):
    """Custom RISK_THRESHOLD_LOW and RISK_THRESHOLD_HIGH govern both risk_level and is_fraud_predicted."""
    payload = {
        'amount': 300.0,
        'transaction_type': 'Payment',
        'channel': 'Mobile Banking',
        'location': 'Domestic',
        'device': 'Mobile App (Recognized)',
        'frequency_24h': 1,
        'account_age_days': 400,
        'previous_amount': 250.0,
    }

    orig_low = app.config.get('RISK_THRESHOLD_LOW')
    orig_high = app.config.get('RISK_THRESHOLD_HIGH')
    try:
        with app.app_context():
            # Lower custom thresholds: 0.20 / 0.60
            app.config['RISK_THRESHOLD_LOW'] = 0.20
            app.config['RISK_THRESHOLD_HIGH'] = 0.60

            _mock_pipeline_probability(monkeypatch, 0.1999)
            _, pred_low, _ = PredictionService.predict_transaction(payload, auto_commit=False)
            assert pred_low.risk_level == 'Low'
            assert pred_low.is_fraud_predicted is False

            _mock_pipeline_probability(monkeypatch, 0.5999)
            _, pred_med, _ = PredictionService.predict_transaction(payload, auto_commit=False)
            assert pred_med.risk_level == 'Medium'
            assert pred_med.is_fraud_predicted is False

            _mock_pipeline_probability(monkeypatch, 0.60)
            _, pred_high, _ = PredictionService.predict_transaction(payload, auto_commit=False)
            assert pred_high.risk_level == 'High'
            assert pred_high.is_fraud_predicted is True

            # Higher custom high-risk threshold (0.85) must NOT hardcode 0.70
            app.config['RISK_THRESHOLD_LOW'] = 0.25
            app.config['RISK_THRESHOLD_HIGH'] = 0.85

            _mock_pipeline_probability(monkeypatch, 0.75)
            _, pred_strict_med, _ = PredictionService.predict_transaction(payload, auto_commit=False)
            assert pred_strict_med.risk_level == 'Medium'
            assert pred_strict_med.is_fraud_predicted is False

            _mock_pipeline_probability(monkeypatch, 0.85)
            _, pred_strict_high, _ = PredictionService.predict_transaction(payload, auto_commit=False)
            assert pred_strict_high.risk_level == 'High'
            assert pred_strict_high.is_fraud_predicted is True
    finally:
        app.config['RISK_THRESHOLD_LOW'] = orig_low
        app.config['RISK_THRESHOLD_HIGH'] = orig_high


def test_dashboard_statistics_consistent_with_high_risk_fraud_classification(app, monkeypatch):
    """Dashboard summary and chart fraud counts must match High-risk counts and exclude Medium-risk predictions."""
    from app.models import User
    from app.services.analytics_service import AnalyticsService

    with app.app_context():
        isolated_user = User(name='Threshold Check', email='thresh@test.com', role='user')
        isolated_user.set_password('ThreshPass123!')
        from app.extensions import db
        db.session.add(isolated_user)
        db.session.commit()
        user_id = isolated_user.id

        base_payload = {
            'amount': 400.0,
            'transaction_type': 'Transfer',
            'channel': 'Mobile Banking',
            'location': 'Domestic',
            'device': 'Mobile App (Recognized)',
            'frequency_24h': 2,
            'account_age_days': 365,
            'previous_amount': 350.0,
        }

        for prob in (0.15, 0.55, 0.68, 0.70, 0.92):
            _mock_pipeline_probability(monkeypatch, prob)
            PredictionService.predict_transaction(base_payload, user_id=user_id, auto_commit=True)

        summary = AnalyticsService.get_dashboard_summary(user_id=user_id, is_admin=False)
        charts = AnalyticsService.get_chart_data(user_id=user_id, is_admin=False)

        assert summary['total_analyzed'] == 5
        assert summary['low_risk_count'] == 1
        assert summary['medium_risk_count'] == 2
        assert summary['suspicious_count'] == 2
        assert summary['high_risk_count'] == 2
        assert summary['fraud_count'] == summary['high_risk_count'] == 2
        assert summary['legitimate_count'] == summary['low_risk_count'] + summary['medium_risk_count'] == 3
        assert summary['fraud_rate'] == pytest.approx(40.0)

        assert charts['risk_distribution']['values'] == [1, 2, 2]
        assert charts['outcome_distribution']['values'] == [3, 2]
