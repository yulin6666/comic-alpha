"""Authenticated clients for business tests; auth tests use raw clients."""
import os
from flask.testing import FlaskClient
class AccountClient(FlaskClient):
    def open(self,*args,**kwargs):
        if kwargs.get('method','GET').upper() not in {'GET','HEAD','OPTIONS'}:
            with self.session_transaction() as value:token=value.get('csrf')
            if token:kwargs['headers']={'X-CSRF-Token':token,**kwargs.get('headers',{})}
        return super().open(*args,**kwargs)
def signed_client(application):
    os.environ['OPENAI_API_KEY']='SERVER-TEST-KEY';os.environ['PANELPLAY_IMAGE_MODEL']='gpt-image-2'
    application.test_client_class=AccountClient
    client=application.test_client();client.get('/api/config')
    result=client.post('/api/auth/register',json={'email':'reader@example.test','name':'You','password':'fixture-password-123'})
    assert result.status_code==201,result.get_json()
    return client
