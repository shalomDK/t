#!/usr/bin/env python3
"""Optional FCM wake-up push. Requires secrets FCM_SERVICE_ACCOUNT_JSON, FCM_TOPIC (never committed).
Sends a data-only message to the topic so the app syncs immediately after a new feed commit.
NOT configured/tested in this repo: needs a Firebase project + google-services.json in the app (see README)."""
import json, os, sys
try:
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
except ImportError:
    sys.exit("pip install google-auth requests to use FCM")
import urllib.request as ur
info = json.loads(os.environ["FCM_SERVICE_ACCOUNT_JSON"]); topic = os.environ["FCM_TOPIC"]
cred = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/firebase.messaging"]); cred.refresh(Request())
body = {"message": {"topic": topic, "data": {"type": "sync"}, "android": {"priority": "HIGH"}}}
r = ur.Request(f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send", json.dumps(body).encode(),
               {"Authorization": "Bearer " + cred.token, "Content-Type": "application/json"})
print(ur.urlopen(r).read().decode())
