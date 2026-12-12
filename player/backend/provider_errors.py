"""Safe, actionable provider failures without exposing upstream response bodies."""

def provider_error_response(error):
    status = getattr(error, 'status_code', None)
    response = getattr(error, 'response', None)
    if status is None and response is not None:
        status = getattr(response, 'status_code', None)
    module = type(error).__module__
    name = type(error).__name__.lower()
    text = str(error).lower()
    provider = module.startswith(('openai', 'httpx', 'requests', 'google.genai'))
    codex = isinstance(error, ValueError) and any(word in text for word in ('codex credential', 'codex login', 'codex auth', 'sign in to codex'))
    if status in (401, 403) or codex or (provider and 'authentication' in name):
        return {'error': 'The model service could not authenticate. Check your API key, or sign in to Codex again if using local Codex. Your work is saved.', 'code': 'provider_auth'}, 401
    if status == 429:
        return {'error': 'The model service is out of credit or receiving too many requests. Check your provider account and try again later. Your work is saved.', 'code': 'provider_quota'}, 429
    if provider and 'connecttimeout' in name:
        return {'error': 'The connection to the image service timed out. Check your network or proxy. Photos are saved; unfinished pages are refunded.', 'code': 'provider_connect_timeout'}, 504
    if provider and ('timeout' in name or 'timed out' in text or isinstance(error, TimeoutError)):
        return {'error': 'The model service timed out. Completed pages are saved; unfinished pages are refunded. Please try again later.', 'code': 'provider_timeout'}, 504
    if provider and (status in (400, 404, 422) or 'badrequest' in name):
        return {'error': 'The model service does not support this model or request. Check the model name, API base URL and provider capabilities. Your work is saved.', 'code': 'provider_configuration'}, 400
    if provider or (isinstance(error, ValueError) and ('codex' in text or 'http ' in text)):
        return {'error': 'Unable to reach the model service. Check your network and API base URL, then try again. Completed pages are saved.', 'code': 'provider_unavailable'}, 503
    return None
