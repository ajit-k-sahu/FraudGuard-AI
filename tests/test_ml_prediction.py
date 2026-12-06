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
