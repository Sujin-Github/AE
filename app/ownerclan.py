"""Ownerclan read-only integration. Production orders are NOT sent from here."""
import os,requests
class OwnerclanError(RuntimeError):pass
class Client:
    def __init__(self,production=False):
        self.production=production
        self.endpoint='https://api.ownerclan.com/v1/graphql' if production else 'https://api-sandbox.ownerclan.com/v1/graphql'
        self.auth='https://auth.ownerclan.com/auth' if production else 'https://auth-sandbox.ownerclan.com/auth'
        # A token manually issued in the Ownerclan API Center can be used
        # directly, including for social-login accounts without a local password.
        raw_token=(os.getenv('OWNERCLAN_JWT_TOKEN') or '').strip()
        if raw_token.lower().startswith('bearer '):
            raw_token=raw_token[7:].strip()
        self.token=raw_token or None
        self.username=os.getenv('OWNERCLAN_USERNAME')
        self.password=os.getenv('OWNERCLAN_PASSWORD')
        if not self.token and not (self.username and self.password):
            raise OwnerclanError('Set OWNERCLAN_JWT_TOKEN, or OWNERCLAN_USERNAME and OWNERCLAN_PASSWORD in .env')
    def _login(self):
        r=requests.post(self.auth,json={'service':'ownerclan','userType':'seller','username':self.username,'password':self.password},timeout=20)
        r.raise_for_status();data=r.json()
        self.token=data.get('token') or data.get('accessToken') or (data.get('data') or {}).get('token')
        if not self.token:raise OwnerclanError('No JWT found in response. Check service response schema.')
    def graphql(self,query,variables):
        if not self.token:self._login()
        response=requests.post(self.endpoint,json={'query':query,'variables':variables},
         headers={'Authorization':'Bearer '+self.token},timeout=25)
        response.raise_for_status(); body=response.json()
        if body.get('errors'):raise OwnerclanError('GraphQL error (see official API schema for requested fields)')
        return body['data']
    def get_item(self,key):
        return self.graphql('query($key:String!){item(key:$key){name model options{price quantity optionAttributes{name value}}}}',{'key':key})['item']
