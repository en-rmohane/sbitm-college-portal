import json
import os
import firebase_admin
from firebase_admin import credentials, db, storage

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Firebase Initialization
# Use service account file if it exists, otherwise assume environment variables (for Vercel)
SERVICE_ACCOUNT_PATH = os.path.join(BASE_DIR, 'serviceAccountKey.json')

if not firebase_admin._apps:
    if os.path.exists(SERVICE_ACCOUNT_PATH):
        cred = credentials.Certificate(SERVICE_ACCOUNT_PATH)
    else:
        # Fallback for Vercel Environment Variables
        import json as py_json
        cred_dict = {
            "type": "service_account",
            "project_id": os.environ.get("FIREBASE_PROJECT_ID"),
            "private_key": os.environ.get("FIREBASE_PRIVATE_KEY", "").replace("\\n", "\n"),
            "client_email": os.environ.get("FIREBASE_CLIENT_EMAIL"),
            "token_uri": "https://oauth2.googleapis.com/token",
        }
        # Only try if at least one crucial var is set
        if cred_dict["project_id"]:
            cred = credentials.Certificate(cred_dict)
        else:
            cred = None

    if cred:
        # Construct the most common Firebase RTDB URL format
        db_url = f'https://{cred.project_id}-default-rtdb.firebaseio.com/'
        
        # Determine the storage bucket (configurable via environment variable)
        default_bucket = f'{cred.project_id}.appspot.com'
        bucket_url = os.environ.get('FIREBASE_STORAGE_BUCKET', default_bucket)
        
        firebase_admin.initialize_app(cred, {
            'databaseURL': db_url,
            'storageBucket': bucket_url
        })
    else:
        print("Warning: Firebase not initialized. Using local filesystem fallback.")

def load_json(filename):
    """Loads data from Firebase RTDB if available, otherwise from local JSON."""
    # Use filename without .json as key
    key = filename.replace('.json', '')
    
    if firebase_admin._apps:
        try:
            ref = db.reference(key)
            data = ref.get()
            # If data is None or an empty list/dict, we might want to fallback if local data exists
            if data:
                return data
        except Exception as e:
            print(f"Firebase fetch failed for {key}, falling back to local: {e}")

    # Fallback to local
    filepath = os.path.join(BASE_DIR, 'data', filename)
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        print(f"Local load error for {filename}: {e}")
        return []

def save_json(filename, data):
    """Saves data to local JSON file, and syncs to Firebase RTDB if available."""
    key = filename.replace('.json', '')
    
    # Save to local JSON first
    filepath = os.path.join(BASE_DIR, 'data', filename)
    saved_locally = False
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        saved_locally = True
    except OSError as e:
        print(f"Local save error for {filename}: {e}")

    # Sync to Firebase if initialized
    if firebase_admin._apps:
        try:
            ref = db.reference(key)
            ref.set(data)
        except Exception as e:
            print(f"Firebase save error for {key}: {e}")

    return saved_locally

def get_faculty_by_dept(faculty_list):
    """Groups faculty by department for display, prioritizing Administration and sorting by role."""
    from collections import OrderedDict
    grouped = {}
    for fac in faculty_list:
        dept = fac.get('department', 'Other')
        if dept not in grouped:
            grouped[dept] = []
        grouped[dept].append(fac)
    
    # Define role priority
    role_priority = {
        'Principal': 1,
        'Vice-Principal': 2,
        'HOD': 3,
        'Faculty': 4
    }
    
    # Custom department order as requested
    dept_order = {
        'Administration': 0,
        'Computer Science & Engineering': 1,
        'AI & Data Science': 2,
        'Civil Engineering': 3,
        'Mechanical Engineering': 4,
        'Electrical & Electronics Engineering': 5,
        'Polytechnic (Diploma)': 6,
        'Basic Humanities & Sciences': 7
    }
    
    # Sort by the defined order, with unknown departments at the end
    sorted_depts = sorted(grouped.keys(), key=lambda x: dept_order.get(x, 99))
    
    ordered_grouped = OrderedDict()
    for dept in sorted_depts:
        # Sort members within this department
        # 1. By role priority, 2. Alphabetically by name
        members = grouped[dept]
        members.sort(key=lambda x: (role_priority.get(x.get('role', 'Faculty'), 4), x.get('name', '')))
        ordered_grouped[dept] = members
    return ordered_grouped
