"""Tests for the PyTorch port of ConvMHSA. Tiny random arrays only; no dataset needed."""

import numpy as np
import pytest
import torch

from aircraft_maintenance.deep import (
    ConvMHSA,
    ConvMHSAClassifier,
    SensorScaler,
    TrainConfig,
    _SamePadConv1d,
    count_parameters,
    prepare_sequences,
)

# A small network so the training tests run in seconds. The conv layers keep their
# published sizes; only the encoder is smaller.
SMALL = {"d_model": 32, "n_heads": 4, "d_ff": 64, "n_layers": 1}


def _toy_data(n: int, steps: int, sensors: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Flights before maintenance (y = 1) have sensor 0 shifted up by 3. Easy to separate."""
    rng = np.random.default_rng(seed)
    y = np.tile([0, 1], n // 2)
    x = rng.normal(size=(n, steps, sensors)).astype(np.float32)
    x[y == 1, :, 0] += 3.0
    return x, y


def test_parameter_count_matches_keras_model():
    # Keras summary in the original notebook: backbone 10,153,344 plus a 513-parameter head.
    assert count_parameters(ConvMHSA()) == 10_153_344 + 513


@pytest.mark.parametrize("steps", [64, 63, 4096])
def test_forward_shape_and_time_reduction(steps):
    model = ConvMHSA(n_sensors=23).eval()
    x = torch.randn(2, steps, 23)
    with torch.no_grad():
        features = model.convs(x.transpose(1, 2))
        logits = model(x)
    # Three stride-2 convolutions with "same" padding: ceil three times.
    expected = steps
    for _ in range(3):
        expected = -(-expected // 2)
    assert features.shape == (2, 512, expected)
    assert logits.shape == (2,)


def test_same_padding_follows_keras_rule():
    conv = _SamePadConv1d(1, 1, kernel_size=7, stride=2)
    with torch.no_grad():
        conv.conv.weight.zero_()
        conv.conv.weight[0, 0, 0] = 1.0  # output picks the first input of each window
        conv.conv.bias.zero_()
    x = torch.arange(1.0, 9.0).reshape(1, 1, 8)  # values 1..8
    out = conv(x).flatten().tolist()
    # Keras pads 5 steps for length 8: 2 on the left, 3 on the right.
    # Padded input: 0 0 1 2 3 4 5 6 7 8 0 0 0. Windows start at positions 0, 2, 4, 6,
    # which hold 0 (pad), 1, 3, 5.
    assert out == [0.0, 1.0, 3.0, 5.0]


def test_prepare_sequences_keeps_last_steps_and_pads_with_nan():
    long = np.arange(10, dtype=np.float32).reshape(5, 2)  # 5 steps, 2 sensors
    short = np.ones((2, 2), dtype=np.float32)
    out = prepare_sequences([long, short], max_length=3)
    assert out.shape == (2, 3, 2)
    np.testing.assert_array_equal(out[0], long[-3:])
    np.testing.assert_array_equal(out[1, :2], short)
    assert np.isnan(out[1, 2]).all()


def test_scaler_uses_training_values_only_and_zeroes_nan():
    train = np.array([[[0.0, 10.0], [2.0, np.nan]]], dtype=np.float32)  # (1, 2, 2)
    test = np.array([[[4.0, 20.0], [np.nan, 5.0]]], dtype=np.float32)
    scaler = SensorScaler().fit(train)
    np.testing.assert_allclose(scaler.mins_, [0.0, 10.0])
    out = scaler.transform(test)
    # Sensor 0 range 2 from training; sensor 1 is constant in training, so its range is set to 1.
    np.testing.assert_allclose(out[0, 0], [2.0, 10.0])
    np.testing.assert_allclose(out[0, 1], [0.0, -5.0])
    assert out.dtype == np.float32


def test_predict_proba_shape_and_range():
    x, y = _toy_data(8, 32, 3, seed=1)
    clf = ConvMHSAClassifier(TrainConfig(max_epochs=1, batch_size=4), **SMALL)
    clf.fit(x, y, x[:4], y[:4])
    p = clf.predict_proba(x)
    assert p.shape == (8,)
    assert ((p >= 0) & (p <= 1)).all()


def test_training_reduces_loss_on_separable_toy_problem():
    x, y = _toy_data(64, 32, 3, seed=2)
    xv, yv = _toy_data(32, 32, 3, seed=3)
    cfg = TrainConfig(learning_rate=3e-4, batch_size=16, max_epochs=8, patience=8, seed=0)
    clf = ConvMHSAClassifier(cfg, **SMALL).fit(x, y, xv, yv)
    history = clf.history
    assert history.train_loss[-1] < history.train_loss[0]
    assert min(history.val_loss) < history.val_loss[0]
    accuracy = ((clf.predict_proba(xv) > 0.5) == yv).mean()
    assert accuracy >= 0.9


def test_same_seed_gives_identical_predictions():
    x, y = _toy_data(16, 32, 3, seed=4)
    cfg = TrainConfig(learning_rate=1e-3, batch_size=8, max_epochs=2, seed=7)
    p1 = ConvMHSAClassifier(cfg, **SMALL).fit(x, y, x, y).predict_proba(x)
    p2 = ConvMHSAClassifier(cfg, **SMALL).fit(x, y, x, y).predict_proba(x)
    np.testing.assert_array_equal(p1, p2)


def test_early_stopping_restores_best_epoch():
    x, y = _toy_data(16, 32, 3, seed=5)
    # Validation labels are flipped, so validation loss rises as training fits the data.
    cfg = TrainConfig(learning_rate=1e-3, batch_size=8, max_epochs=30, patience=2, seed=0)
    clf = ConvMHSAClassifier(cfg, **SMALL).fit(x, y, x, 1 - y)
    h = clf.history
    assert h.stopped_early
    assert len(h.val_loss) == h.best_epoch + 1 + cfg.patience
    assert h.val_loss[h.best_epoch] == min(h.val_loss)


def test_rejects_bad_inputs():
    x, y = _toy_data(4, 16, 2, seed=6)
    clf = ConvMHSAClassifier(TrainConfig(max_epochs=1), **SMALL)
    with pytest.raises(ValueError):
        clf.fit(x[0], y, x, y)  # 2D input
    with pytest.raises(ValueError):
        clf.fit(x, y + 1, x, y)  # labels not 0/1
    with pytest.raises(RuntimeError):
        clf.predict_proba(x)  # not fitted
