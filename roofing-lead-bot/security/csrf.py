import secrets
from functools import wraps
from flask import request, jsonify

def generate_csrf_token() -> str:
    return secrets.token_hex(24)

def csrf_protect(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return f(*args, **kwargs)
        
        token = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token')
        if not token and request.is_json and isinstance(request.get_json(silent=True), dict):
            token = request.get_json(silent=True).get('csrf_token')

        if 't2b_session' in request.cookies and not token:
            return jsonify({'error': 'CSRF token missing. Provide X-CSRF-Token header.'}), 403

        return f(*args, **kwargs)
    return decorated
