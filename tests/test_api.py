import io

from fastapi.testclient import TestClient
from PIL import Image

import backend.main as main_module

client = TestClient(main_module.app)


class FakeBox:
    def __init__(self, cls_name, conf, xyxy):
        self.cls = [cls_name]
        self.conf = [conf]
        self.xyxy = [xyxy]


class FakeResult:
    def __init__(self):
        self.boxes = [FakeBox(0, 0.92, [10, 20, 110, 130]), FakeBox(1, 0.81, [140, 30, 200, 120])]
        self.names = {0: 'no-hardhat', 1: 'person'}

    def plot(self):
        return None


class FakeModel:
    def __init__(self):
        self.names = {0: 'no-hardhat', 1: 'person'}

    def __call__(self, source, imgsz, conf, max_det, verbose):
        return [FakeResult()]


def test_home_endpoint():
    response = client.get('/')
    assert response.status_code == 200
    assert 'BuildSight-AI' in response.json()['message']


def test_health_endpoint():
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'healthy'
    assert 'model_loaded' in response.json()


def test_invalid_upload_is_rejected():
    response = client.post(
        '/predict',
        files={'file': ('bad.txt', b'not-an-image', 'text/plain')},
    )
    assert response.status_code == 400
    assert 'image' in response.json()['detail'].lower()


def test_unsupported_extension_is_rejected():
    response = client.post(
        '/predict',
        files={'file': ('bad.pdf', b'%PDF-1.4', 'application/pdf')},
    )
    assert response.status_code == 400
    assert 'image' in response.json()['detail'].lower()


def test_predict_with_mock_model(monkeypatch):
    monkeypatch.setattr(main_module, 'model', FakeModel())

    image = Image.new('RGB', (240, 160), color='white')
    image_buffer = io.BytesIO()
    image.save(image_buffer, format='JPEG')
    response = client.post(
        '/predict',
        files={'file': ('site.jpg', image_buffer.getvalue(), 'image/jpeg')},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload['filename'] == 'site.jpg'
    assert payload['detection_count'] >= 1
    assert payload['safety_score'] <= 100
    assert 'severity' in payload
    assert 'risk_factors' in payload
    assert 'recommendations' in payload


def test_predict_reports_model_not_configured(monkeypatch):
    monkeypatch.setattr(main_module, 'model', None)
    image = Image.new('RGB', (20, 20), color='white')
    image_buffer = io.BytesIO()
    image.save(image_buffer, format='PNG')
    response = client.post('/predict', files={'file': ('site.png', image_buffer.getvalue(), 'image/png')})
    assert response.status_code == 503
    assert 'not configured' in response.json()['detail'].lower()


def test_flood_model_is_explicitly_not_configured():
    image = Image.new('RGB', (20, 20), color='blue')
    image_buffer = io.BytesIO()
    image.save(image_buffer, format='PNG')
    response = client.post('/flood/predict', files={'file': ('site.png', image_buffer.getvalue(), 'image/png')})
    assert response.status_code == 503
    assert 'flood detection model' in response.json()['detail'].lower()


def test_safety_score_calculation():
    score = main_module.score_detections([
        {'class': 'no-hardhat', 'confidence': 0.9, 'bounding_box': [1, 2, 3, 4]},
        {'class': 'person', 'confidence': 0.7, 'bounding_box': [5, 6, 7, 8]},
    ])
    assert score['safety_score'] >= 0
    assert score['severity'] in {'LOW', 'MEDIUM', 'HIGH'}
    assert len(score['risk_factors']) >= 1
    assert len(score['recommendations']) >= 1


def test_auth_register_login():
    user = 'pytest_user_1'
    register = client.post(
        '/auth/register',
        json={'username': user, 'password': 'Test@1234', 'role': 'user'},
    )
    assert register.status_code == 200
    payload = register.json()
    assert payload['username'] == user
    assert 'token' in payload

    login = client.post(
        '/auth/login',
        json={'username': user, 'password': 'Test@1234'},
    )
    assert login.status_code == 200
    assert login.json()['username'] == user


def test_unauthorized_authority_access():
    response = client.get('/reports', headers={'Authorization': 'Bearer invalid-token'})
    assert response.status_code == 401


def test_user_cannot_update_repair_status():
    register = client.post(
        '/auth/register',
        json={'username': 'pytest_user_2', 'password': 'Test@1234', 'role': 'user'},
    )
    token = register.json()['token']
    response = client.patch(
        '/reports/1/status',
        headers={'Authorization': f'Bearer {token}'},
        json={'status': 'Resolved'},
    )
    assert response.status_code == 403


def test_create_inspection_and_fetch_it():
    created = client.post(
        '/inspections',
        json={
            'site_name': 'Test Site',
            'latitude': 12.34,
            'longitude': 56.78,
            'score': 72,
            'severity': 'MEDIUM',
            'detections': [{'class': 'no-hardhat', 'confidence': 0.91, 'bounding_box': [1, 2, 3, 4]}],
            'recommendations': ['Wear a helmet'],
            'annotated_image': '/results/sample.jpg',
        },
    )
    assert created.status_code == 200
    inspection_id = created.json()['id']
    fetched = client.get(f'/inspections/{inspection_id}')
    assert fetched.status_code == 200
    assert fetched.json()['site_name'] == 'Test Site'
    assert fetched.json()['latitude'] == 12.34
    assert fetched.json()['longitude'] == 56.78
    assert fetched.json()['risk_factors'] == []
    assert fetched.json()['repair_status'] == 'Open'

    listing = client.get('/inspections')
    assert listing.status_code == 200
    assert any(item['id'] == inspection_id for item in listing.json())


def test_authority_can_update_repair_status():
    register = client.post(
        '/auth/register',
        json={'username': 'pytest_authority_1', 'password': 'Test@1234', 'role': 'authority'},
    )
    token = register.json()['token']
    reports = client.get('/reports', headers={'Authorization': f"Bearer {token}"})
    assert reports.status_code == 200
    report_id = reports.json()[0]['id']
    response = client.patch(
        f'/reports/{report_id}/status',
        headers={'Authorization': f"Bearer {token}"},
        json={'status': 'Resolved', 'remarks': 'Verified by authority'},
    )
    assert response.status_code == 200
    assert response.json()['status'] == 'Resolved'


def test_invalid_inspection_id():
    response = client.get('/inspections/999999')
    assert response.status_code == 404
