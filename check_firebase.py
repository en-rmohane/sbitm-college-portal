import firebase_admin
from firebase_admin import credentials, db
import os

# Firebase Initialization
SERVICE_ACCOUNT_PATH = 'serviceAccountKey.json'
if not os.path.exists(SERVICE_ACCOUNT_PATH):
    print("Error: serviceAccountKey.json not found!")
    exit(1)

cred = credentials.Certificate(SERVICE_ACCOUNT_PATH)
if not firebase_admin._apps:
    firebase_admin.initialize_app(cred, {
        'databaseURL': f'https://{cred.project_id}-default-rtdb.firebaseio.com/'
    })

def check_data():
    print("--- Firebase Database Status ---")
    keys = ['news', 'faculty', 'departments', 'activities', 'placements', 'announcements']
    for key in keys:
        ref = db.reference(key)
        data = ref.get()
        if data:
            count = len(data) if isinstance(data, list) else (len(data.get('stories', [])) if isinstance(data, dict) else 1)
            print(f"[OK] {key.capitalize()}: {count} records found.")
        else:
            print(f"[MISSING] {key.capitalize()}: No data found in Firebase.")

if __name__ == '__main__':
    check_data()
