import os
from requests_oauthlib import OAuth2Session
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '..', '..', '.env'))

# Load credentials from environment variables
CLIENT_ID = os.getenv('QBO_CLIENT_ID')
CLIENT_SECRET = os.getenv('QBO_CLIENT_SECRET')
REDIRECT_URI = os.getenv('QBO_REDIRECT_URI')
SCOPE = ['com.intuit.quickbooks.accounting']

AUTH_URL = 'https://appcenter.intuit.com/connect/oauth2'
TOKEN_URL = 'https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer'

def get_qbo_tokens():
        # Extract and print tokens
    access_token = os.getenv('QBO_Access_Token')
    refresh_token = os.getenv('QBO_Refresh_Token')
    realm_id = os.getenv('QBO_REALM_ID')

    print(f'\n✅ Access Token: {access_token}')
    print(f'🔄 Refresh Token: {refresh_token}')
    print(f'🏢 Realm ID: {realm_id}')

    return access_token, refresh_token, realm_id

if __name__ == '__main__':
    get_qbo_tokens()