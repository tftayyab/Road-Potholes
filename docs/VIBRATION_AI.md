# Windowed vibration AI module

This add-on analyzes a window of multi-axis accelerometer samples rather than treating a single reading as a pothole.

## API
`POST /api/sensors/classify-window` (authenticated roles) accepts JSON:

```json
{"samples":[{"ax":0.1,"ay":0.2,"az":1.0}, ...], "device_id":"MOTO-01", "latitude":24.86,"longitude":67.01,"speed_kmh":35}
```

At least 20 samples are required. Features include axis RMS, vector magnitude, standard deviation, peak, 95th percentile, crest factor and kurtosis. Both GPS coordinates must be supplied together. A successful analysis is saved as a `sensor_window_events` record with its source (simulated/device), model mode, features and probabilities. `GET /api/sensors/window-events` lists saved events, and `GET /api/reports/export?kind=vibration_windows` exports them. If a trained `backend/vibration_model.joblib` exists, it returns model probabilities. Otherwise it reports an explicitly non-trained heuristic impact flag; this is **not pothole-specific**. Window results remain review-only and do not automatically create a verified defect or change road condition scores.

## Training a model
CSV requires `ax,ay,az,label`. Prefer a `recording_id` column so each complete labelled recording becomes one feature window. The script uses a stratified split over those grouped recordings. For a stronger real-world evaluation, collect separate drives from different motorcycles/riders and keep entire devices or drives out of the test set.

```bash
cd backend
pip install -r requirements.txt
pip install scikit-learn joblib numpy
python train_vibration_model.py path/to/labeled_sensor.csv --window 100
```

Each `recording_id` must have one consistent label; each complete recording becomes one feature window. Every label needs at least two independent recordings for the split. You can pass `--output /tmp/vibration_model.joblib` to test training without overwriting the project model. The saved model is local and is not committed by default. Train using genuinely labelled, sufficiently diverse recordings. Keep sensor units, calibration, mounting orientation and sampling rate consistent between training and the motorcycle device. Classes should reflect the labels actually present (e.g., pothole, bump, normal); do not fabricate classes or metrics. The model is not field-validated and should be treated as decision support until tested on independent local drives.
