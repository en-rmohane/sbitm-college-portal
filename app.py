import os
from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.utils import secure_filename
from functools import wraps
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
import utils
import uuid
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
import json

from dotenv import load_dotenv

# Load local .env (for SMTP/local development). This file is git-ignored by .gitignore.
load_dotenv()

app = Flask(__name__)

# Security Requirements Configuration
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'default-dev-key-change-it-in-prod')
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024 # 10MB limit
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf', 'doc', 'docx'}

# Security Middlewares
csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["2000 per day", "500 per hour"],
    storage_uri="memory://",
    default_limits_exempt_when=lambda: request.path.startswith('/static')
)

# --- Suspension Settings ---
# Set to True to suspend the website and block all page links. Set to False to make it live.
IS_SUSPENDED = False

@app.before_request
def check_suspension():
    if not IS_SUSPENDED:
        return
        
    # Allow static files just in case
    if request.path.startswith('/static') or request.path == '/favicon.ico':
        return
    
    html = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Website Unavailable</title>
    <style>
        body {
            background-color: #ffffff;
            color: #000000;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            height: 100vh;
            margin: 0;
            padding: 20px;
            box-sizing: border-box;
            text-align: center;
        }
        h1 {
            font-size: 24px;
            font-weight: 500;
            line-height: 1.5;
            max-width: 600px;
        }
    </style>
</head>
<body>
    <h1>This website has been taken down by the developers.</h1>
</body>
</html>"""
    return html, 402

app.config['UPLOAD_FOLDER'] = 'static/images/faculty'
app.config['GALLERY_FOLDER'] = 'static/images/gallery'
app.config['NEWS_FOLDER'] = 'static/images/news'
app.config['PLACEMENTS_FOLDER'] = 'static/images/placements'
app.config['FACILITIES_FOLDER'] = 'static/images/facilities'
app.config['ACTIVITIES_FOLDER'] = 'static/images/activities'
app.config['LABS_FOLDER'] = 'static/images/labs'
app.config['DOCS_FOLDER'] = 'static/docs/affiliations'
app.config['TIMETABLE_FOLDER'] = 'static/images/timetable'

# Admin Credentials (Fetched from Environment Variables in Production)
app.config['ADMIN_USERNAME'] = os.environ.get('ADMIN_USERNAME', 'SBITM_Admin_2024')
app.config['ADMIN_PASSWORD_HASH'] = os.environ.get('ADMIN_PASSWORD_HASH', 'scrypt:32768:8:1$t6wHsPWXNweQousk$06c669a92d2c1fbef2cf38b7faf6732bf45b2f842ebc4e6a4946ee3ff062dad95e887c0bb8389435987c5bba43324f269dd3971896ea7c5f5dbb56ae34639c33')

# Helper for directory creation
def safe_makedirs(path):
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        if e.errno == 30: # Read-only file system
            print(f"Warning: Could not create directory {path} (Read-only filesystem)")
        else:
            raise

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Helper to save uploaded files safely (handles Firebase Cloud Storage)
def save_file_safely(file, folder):
    if not file or not allowed_file(file.filename):
        return ""
    
    filename = secure_filename(file.filename)
    if not filename:
        return ""
        
    # Standard path for local development fallback
    target_path = os.path.join(folder, filename)
    
    # Firebase Storage Upload
    from firebase_admin import storage
    try:
        bucket = storage.bucket()
        if bucket:
            # Create a unique blob name using UUID to avoid collisions
            ext = os.path.splitext(filename)[1]
            blob_name = f"{folder}/{uuid.uuid4()}{ext}"
            blob = bucket.blob(blob_name)
            
            # Reset file pointer and upload
            file.seek(0)
            # Use a shorter timeout (e.g., 5 seconds) for faster fallback when offline
            blob.upload_from_file(file, content_type=file.content_type, timeout=5)
            
            # Make the blob publicly viewable
            blob.make_public()
            print(f"Uploaded to Firebase: {blob.public_url}")
            return blob.public_url
    except Exception as e:
        print(f"Firebase Storage upload error (failing fast): {e}")

    # Fallback to local /tmp on Vercel or local static folder
    try:
        base_folder = '/tmp' if os.environ.get('VERCEL') else '.'
        full_folder = os.path.join(base_folder, folder)
        os.makedirs(full_folder, exist_ok=True)
        
        final_path = os.path.join(full_folder, filename)
        file.seek(0)
        file.save(final_path)
        return filename
    except Exception as e:
        print(f"Fallback save error: {e}")
        return ""

# Custom route to serve static files (handles static folder and /tmp on Vercel)
@app.route('/static/<path:filename>')
def serve_static_files(filename):
    from flask import send_from_directory
    # Try standard static first
    static_folder = os.path.join(app.root_path, 'static')
    if os.path.exists(os.path.join(static_folder, filename)):
        return send_from_directory(static_folder, filename)
    
    # Fallback to /tmp
    tmp_folder = os.path.join('/tmp', 'static')
    return send_from_directory(tmp_folder, filename)

@app.route('/tmp_images/<path:filename>')
def serve_tmp_images(filename):
    from flask import send_from_directory
    static_images = os.path.join(app.root_path, 'static', 'images')
    if os.path.exists(os.path.join(static_images, filename)):
        return send_from_directory(static_images, filename)
    return send_from_directory(os.path.join('/tmp', 'static', 'images'), filename)

@app.route('/favicon.ico')
def favicon_ico():
    return app.send_static_file('favicon.ico')

@app.route('/favicon.png')
def favicon_png():
    return app.send_static_file('favicon.png')

@app.route('/service-worker.js')
def service_worker():
    return app.send_static_file('js/service-worker.js')

# Ensure upload directory exists locally (won't affect Vercel root but good for local)
if not os.environ.get('VERCEL'):
    safe_makedirs(app.config['UPLOAD_FOLDER'])
    safe_makedirs(app.config['GALLERY_FOLDER'])
    safe_makedirs(app.config['NEWS_FOLDER'])
    safe_makedirs(app.config['PLACEMENTS_FOLDER'])
    safe_makedirs(app.config['FACILITIES_FOLDER'])
    safe_makedirs(app.config['DOCS_FOLDER'])
    safe_makedirs(app.config['TIMETABLE_FOLDER'])
    safe_makedirs(app.config['ACTIVITIES_FOLDER'])
    safe_makedirs(app.config['LABS_FOLDER'])

# Login Required Decorator
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'logged_in' not in session:
            flash('Please log in to access this page.', 'danger')
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function

@app.route('/')
def index():
    news_items = utils.load_json('news.json')
    placement_data = utils.load_json('placements.json')
    stories = placement_data.get('stories', []) if placement_data else []
    announcements = utils.load_json('announcements.json')
    return render_template('index.html', news=news_items, stories=stories, announcements=announcements)

def get_admission_recipient():
    # Admission enquiry receiver
    return (
        os.environ.get('ADMISSION_TO_EMAIL')
        or os.environ.get('ADMISSION_HEAD_EMAIL')
        or os.environ.get('SMTP_TO_EMAIL')
        or 'sisodiya.pankaj90@gmail.com'
    )

def get_principal_recipient():
    # Principal receiver (feedback + general grievances)
    return (
        os.environ.get('PRINCIPAL_TO_EMAIL')
        or os.environ.get('SMTP_TO_EMAIL')
        or 'sbitmprincipal@gmail.com'
    )

def get_women_redressal_recipient():
    # Women redressal receiver (separate inbox)
    return (
        os.environ.get('WOMEN_REDRESSAL_TO_EMAIL')
        or os.environ.get('SMTP_TO_EMAIL')
        or 'meenasune3009@gmail.com'
    )

def send_smtp_email(to_email, subject, body, html_body=None):
    smtp_server = os.environ.get('SMTP_SERVER', 'smtp.gmail.com')
    smtp_port = int(os.environ.get('SMTP_PORT', 587))
    smtp_user = os.environ.get('SMTP_USER', 'sisodiya.pankaj90@gmail.com')
    smtp_pass = os.environ.get('SMTP_PASS', 'hsxmmftizbvkinqg')
    if smtp_pass:
        smtp_pass = smtp_pass.strip('"').strip("'").strip()

    if not smtp_user or not smtp_pass:
        print("Warning: SMTP credentials not set. Skipping email sending.")
        return False

    # Clean subject of any non-ascii characters to prevent header encoding issues
    clean_subject = "".join(c for c in subject if ord(c) < 128)

    msg = MIMEMultipart('alternative')
    msg['From'] = f"SBITM Admission Portal <{smtp_user}>"
    msg['To'] = to_email
    msg['Subject'] = clean_subject
    msg.attach(MIMEText(body, 'plain', 'utf-8'))
    if html_body:
        msg.attach(MIMEText(html_body, 'html', 'utf-8'))

    try:
        server = smtplib.SMTP(smtp_server, smtp_port, timeout=12)
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, [to_email], msg.as_bytes())
        server.quit()
        print(f"[Email] Successfully sent email to {to_email} (Subject: {clean_subject})")
        return True
    except Exception as e:
        print(f"[Email] Error sending email to {to_email}: {e}")
        return False

def send_feedback_email(data):
    recipient = get_principal_recipient()
    ratings = data.get('ratings') or {}
    subject = f"New Feedback Submission - {data.get('department', '')}"
    body = f"""
New Feedback Submission Received:

Student Name: {data.get('student_name', 'Anonymous')}
Student ID: {data.get('student_id', '')}
Department: {data.get('department', '')}
Teacher/Staff: {data.get('teacher_name', '')}

Ratings:
 - Knowledge: {ratings.get('knowledge', '')}
 - Teaching: {ratings.get('teaching', '')}
 - Punctuality: {ratings.get('punctuality', '')}
 - Doubt Solving: {ratings.get('doubt_solving', '')}

Comments:
{data.get('comments', '')}

Date: {data.get('timestamp', '')}
"""
    send_smtp_email(recipient, subject, body)

def send_grievance_email(data):
    recipient = get_principal_recipient()
    subject = f"New Grievance - {data.get('type', '')}"
    body = f"""
New Grievance Received:

Name: {data.get('name', '')}
Phone: {data.get('phone', '')}
Email: {data.get('email', '')}
Type: {data.get('type', '')}

Description:
{data.get('description', '')}

Date: {data.get('timestamp', '')}
"""
    send_smtp_email(recipient, subject, body)

def send_women_redressal_email(data):
    recipient = get_women_redressal_recipient()
    subject = f"New Women Redressal Grievance - {data.get('type', '')}"
    body = f"""
New Women Redressal Grievance Received:

Name: {data.get('name', '')}
Phone: {data.get('phone', '')}
Email: {data.get('email', '')}
Type: {data.get('type', '')}

Description:
{data.get('description', '')}

Date: {data.get('timestamp', '')}
"""
    send_smtp_email(recipient, subject, body)

def send_enquiry_email(data):
    """Sends an email to the configured recipient with enquiry details."""
    recipient = get_admission_recipient()
    subject = f"🎓 New Admission Enquiry: {data.get('name', '')} ({data.get('course', 'Course Enquiry')})"
    
    plain_body = f"""
========================================
NEW ADMISSION ENQUIRY - SBITM BETUL
========================================

Student Name: {data.get('name', '')}
Email: {data.get('email', '')}
Phone Number: {data.get('phone', '')}
Selected Course: {data.get('course', '')}
Message: {data.get('message', 'N/A')}
Submission Time: {data.get('timestamp', '')}

----------------------------------------
This is an automated notification from the SBITM Official College Portal.
"""

    html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
</head>
<body style="font-family: Arial, sans-serif; background-color: #f8fafc; padding: 20px; color: #1e293b;">
    <div style="max-width: 600px; margin: 0 auto; background-color: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);">
        <div style="background: linear-gradient(135deg, #1e3a8a, #0f172a); color: #ffffff; padding: 24px; text-align: center;">
            <h2 style="margin: 0 0 6px; font-size: 20px; color: #f59e0b;">Shri Balaji Institute of Technology & Management</h2>
            <p style="margin: 0; font-size: 14px; color: #cbd5e1;">New Admission Enquiry Notification (2026-27)</p>
        </div>
        <div style="padding: 24px;">
            <p style="font-size: 15px; margin-top: 0;">A new prospective student has submitted an admission enquiry via the college website:</p>
            <table style="width: 100%; border-collapse: collapse; margin: 20px 0;">
                <tr style="background-color: #f1f5f9;">
                    <td style="padding: 10px 14px; font-weight: bold; border: 1px solid #e2e8f0; width: 35%;">Full Name:</td>
                    <td style="padding: 10px 14px; border: 1px solid #e2e8f0; color: #1e3a8a; font-weight: bold;">{data.get('name', '')}</td>
                </tr>
                <tr>
                    <td style="padding: 10px 14px; font-weight: bold; border: 1px solid #e2e8f0;">Phone Number:</td>
                    <td style="padding: 10px 14px; border: 1px solid #e2e8f0;"><a href="tel:{data.get('phone', '')}" style="color: #2563eb; text-decoration: none; font-weight: bold;">{data.get('phone', '')}</a></td>
                </tr>
                <tr style="background-color: #f1f5f9;">
                    <td style="padding: 10px 14px; font-weight: bold; border: 1px solid #e2e8f0;">Email Address:</td>
                    <td style="padding: 10px 14px; border: 1px solid #e2e8f0;"><a href="mailto:{data.get('email', '')}" style="color: #2563eb; text-decoration: none;">{data.get('email', '')}</a></td>
                </tr>
                <tr>
                    <td style="padding: 10px 14px; font-weight: bold; border: 1px solid #e2e8f0;">Selected Course:</td>
                    <td style="padding: 10px 14px; border: 1px solid #e2e8f0; color: #d97706; font-weight: bold;">{data.get('course', '')}</td>
                </tr>
                <tr style="background-color: #f1f5f9;">
                    <td style="padding: 10px 14px; font-weight: bold; border: 1px solid #e2e8f0;">Message / Notes:</td>
                    <td style="padding: 10px 14px; border: 1px solid #e2e8f0;">{data.get('message', 'None provided')}</td>
                </tr>
                <tr>
                    <td style="padding: 10px 14px; font-weight: bold; border: 1px solid #e2e8f0;">Submission Date:</td>
                    <td style="padding: 10px 14px; border: 1px solid #e2e8f0;">{data.get('timestamp', '')}</td>
                </tr>
            </table>
            <div style="background: #eff6ff; border-left: 4px solid #2563eb; padding: 12px 16px; border-radius: 6px; font-size: 13px; color: #1e40af;">
                💡 <strong>Action Required:</strong> Please contact the student at the provided mobile number or email at the earliest convenience.
            </div>
        </div>
        <div style="background-color: #f8fafc; border-top: 1px solid #e2e8f0; padding: 14px; text-align: center; font-size: 12px; color: #64748b;">
            SBITM Betul College Portal &bull; Automated Admission System
        </div>
    </div>
</body>
</html>
"""
    return send_smtp_email(recipient, subject, plain_body, html_body)

@app.route('/submit-enquiry', methods=['POST'])
def submit_enquiry():
    name = request.form.get('name')
    email = request.form.get('email')
    phone = request.form.get('phone')
    course = request.form.get('course')
    message = request.form.get('message')

    if not all([name, email, phone, course]):
        from flask import jsonify
        return jsonify({'status': 'error', 'message': 'Missing required fields'}), 400

    new_enquiry = {
        'id': str(uuid.uuid4()),
        'name': name,
        'email': email,
        'phone': phone,
        'course': course,
        'message': message,
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    }

    # Save to JSON
    enquiries = utils.load_json('enquiries.json')
    if not isinstance(enquiries, list): enquiries = []
    enquiries.append(new_enquiry)
    utils.save_json('enquiries.json', enquiries)

    # Send Email
    send_enquiry_email(new_enquiry)

    # If the request came from JS `fetch()` (layout modal), return JSON.
    # Otherwise do a normal redirect (admission page quick enquiry).
    if request.headers.get('X-CSRFToken'):
        from flask import jsonify
        return jsonify({'status': 'success', 'message': 'Enquiry submitted successfully'})

    flash('Enquiry submitted successfully! Our admission head will contact you shortly.', 'success')
    return redirect(url_for('admission'))

# --- Admin Routes ---
@app.route('/admin/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        # Secure check using password hashing
        if username == app.config['ADMIN_USERNAME'] and \
           check_password_hash(app.config['ADMIN_PASSWORD_HASH'], password):
            session['logged_in'] = True
            session.permanent = True # Use permanent sessions
            flash('Logged in successfully.', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            # Security Note: Generic failure message to avoid username enumeration
            flash('Invalid credentials.', 'danger')
            
    return render_template('admin/login.html')

# --- Global Error Handlers (Production Hardening) ---
@app.errorhandler(404)
def page_not_found(e):
    return render_template('layout.html', content="<div class='container section-padding'><h2>404 - Page Not Found</h2><p>The requested page does not exist.</p></div>"), 404

@app.errorhandler(500)
def server_error(e):
    return render_template('layout.html', content="<div class='container section-padding'><h2>500 - Server Error</h2><p>An internal error occurred. Please try again later.</p></div>"), 500

@app.errorhandler(429)
def ratelimit_handler(e):
    return render_template('layout.html', content="<div class='container section-padding'><h2>429 - Too Many Requests</h2><p>Too many requests from your IP. Please wait before trying again.</p></div>"), 429

@app.errorhandler(400)
def bad_request(e):
    if "CSRF" in str(e):
        return render_template('layout.html', content="<div class='container section-padding'><h2>Security Error</h2><p>CSRF token missing or invalid. Please refresh and try again.</p></div>"), 400
    return render_template('layout.html', content="<div class='container section-padding'><h2>400 - Bad Request</h2><p>Invalid request parameters.</p></div>"), 400


@app.route('/admin/logout')
def admin_logout():
    session.pop('logged_in', None)
    flash('Logged out successfully.', 'info')
    return redirect(url_for('admin_login'))

@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    stats = {
        'faculty': len(utils.load_json('faculty.json')),
        'news': len(utils.load_json('news.json')),
        'activities': len(utils.load_json('activities.json')),
        'grievances': len(utils.load_json('grievances.json')),
        'feedback': len(utils.load_json('feedback.json')),
        'enquiries': len(utils.load_json('enquiries.json'))
    }
    return render_template('admin/dashboard.html', stats=stats)

# --- Faculty Management ---
@app.route('/admin/faculty', methods=['GET', 'POST'])
@login_required
def manage_faculty():
    if request.method == 'POST':
        name = request.form.get('name')
        department = request.form.get('department')
        role = request.form.get('role')
        designation = request.form.get('designation')
        bio = request.form.get('bio')
        experience = request.form.get('experience')
        email = request.form.get('email')
        qualification = request.form.get('qualification')
        specialization = request.form.get('specialization')
        
        # Handle Image Upload
        image_filename = ""
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                image_filename = save_file_safely(file, app.config['UPLOAD_FOLDER'])

        new_faculty = {
            "id": str(uuid.uuid4()),
            "name": name,
            "department": department,
            "role": role,
            "designation": designation,
            "image": image_filename,
            "bio": bio,
            "experience": experience,
            "email": email,
            "qualification": qualification,
            "specialization": specialization
        }
        
        faculty_list = utils.load_json('faculty.json')
        faculty_list.append(new_faculty)
        utils.save_json('faculty.json', faculty_list)
        flash('Faculty member added successfully!', 'success')
        return redirect(url_for('manage_faculty'))
        
    faculty_list = utils.load_json('faculty.json')
    departments_list = utils.load_json('departments.json')
    return render_template('admin/manage_faculty.html', faculty=faculty_list, departments=departments_list)

@app.route('/admin/faculty/edit/<id>', methods=['GET', 'POST'])
@login_required
def edit_faculty(id):
    faculty_list = utils.load_json('faculty.json')
    faculty_member = next((f for f in faculty_list if f['id'] == id), None)
    
    if not faculty_member:
        flash('Faculty member not found.', 'danger')
        return redirect(url_for('manage_faculty'))

    if request.method == 'POST':
        faculty_member['name'] = request.form.get('name')
        faculty_member['department'] = request.form.get('department')
        faculty_member['role'] = request.form.get('role')
        faculty_member['designation'] = request.form.get('designation')
        faculty_member['bio'] = request.form.get('bio')
        faculty_member['experience'] = request.form.get('experience')
        faculty_member['email'] = request.form.get('email')
        faculty_member['qualification'] = request.form.get('qualification')
        faculty_member['specialization'] = request.form.get('specialization')
        faculty_member['google_scholar'] = (request.form.get('google_scholar') or '').strip()
        faculty_member['scopus'] = (request.form.get('scopus') or '').strip()
        faculty_member['orcid'] = (request.form.get('orcid') or '').strip()
        faculty_member['vidwan'] = (request.form.get('vidwan') or '').strip()

        for section_key in (
            'subjects_taught',
            'teaching_experience',
            'phd_supervised',
            'research_projects',
            'consultancy_projects',
            'publications',
            'patents',
        ):
            raw_val = request.form.get(f'{section_key}_json')
            if raw_val is not None:
                try:
                    parsed = json.loads(raw_val)
                    if isinstance(parsed, list):
                        faculty_member[section_key] = parsed
                except (ValueError, TypeError):
                    pass
        
        # Handle Image Upload - Only update if a new file is provided
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                faculty_member['image'] = save_file_safely(file, app.config['UPLOAD_FOLDER'])

        utils.save_json('faculty.json', faculty_list)
        flash('Faculty details updated!', 'success')
        return redirect(url_for('manage_faculty'))
        
    departments_list = utils.load_json('departments.json')
    return render_template('admin/edit_faculty.html', faculty=faculty_member, departments=departments_list)

@app.route('/admin/faculty/delete/<id>')
@login_required
def delete_faculty(id):
    faculty_list = utils.load_json('faculty.json')
    if isinstance(faculty_list, list):
        member = next((f for f in faculty_list if str(f.get('id')) == str(id)), None)
        if member and member.get('image'):
            utils.delete_file_safely(member['image'], app.config['UPLOAD_FOLDER'])
        faculty_list = [f for f in faculty_list if str(f.get('id')) != str(id)]
        utils.save_json('faculty.json', faculty_list)
        flash('Faculty member deleted.', 'info')
    else:
        flash('Failed to load faculty list.', 'danger')
    return redirect(url_for('manage_faculty'))

# --- News Management ---
@app.route('/admin/news', methods=['GET', 'POST'])
@login_required
def manage_news():
    if request.method == 'POST':
        title = request.form.get('title')
        date = request.form.get('date')
        description = request.form.get('description')
        
        # Handle Image Upload
        image_filename = ""
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                image_filename = save_file_safely(file, app.config['NEWS_FOLDER'])
        
        new_item = {
            "id": str(uuid.uuid4()),
            "title": title,
            "date": date,
            "description": description,
            "image": image_filename if image_filename else "https://via.placeholder.com/400x250"
        }
        
        news_list = utils.load_json('news.json')
        news_list.append(new_item)
        utils.save_json('news.json', news_list)
        flash('News item added!', 'success')
        return redirect(url_for('manage_news'))
        
    news_list = utils.load_json('news.json')
    return render_template('admin/manage_news.html', news=news_list)

@app.route('/admin/news/delete/<id>')
@login_required
def delete_news(id):
    news_list = utils.load_json('news.json')
    if isinstance(news_list, list):
        item = next((n for n in news_list if str(n.get('id')) == str(id)), None)
        if item and item.get('image'):
            utils.delete_file_safely(item['image'], app.config['NEWS_FOLDER'])
        news_list = [n for n in news_list if str(n.get('id')) != str(id)]
        utils.save_json('news.json', news_list)
        flash('News item deleted.', 'info')
    else:
        flash('Failed to load news list.', 'danger')
    return redirect(url_for('manage_news'))

@app.route('/admin/news/edit/<id>', methods=['GET', 'POST'])
@login_required
def edit_news(id):
    news_list = utils.load_json('news.json')
    item = next((n for n in news_list if n['id'] == id), None)
    
    if not item:
        flash('News item not found.', 'danger')
        return redirect(url_for('manage_news'))

    if request.method == 'POST':
        item['title'] = request.form.get('title')
        item['date'] = request.form.get('date')
        item['description'] = request.form.get('description')
        
        # Handle Image Upload - Only update if a new file is provided
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                item['image'] = save_file_safely(file, app.config['NEWS_FOLDER'])

        utils.save_json('news.json', news_list)
        flash('News item updated successfully!', 'success')
        return redirect(url_for('manage_news'))
        
    return render_template('admin/edit_news.html', item=item)

# --- Announcement Management ---
@app.route('/admin/announcements', methods=['GET', 'POST'])
@login_required
def manage_announcements():
    if request.method == 'POST':
        text = request.form.get('text')
        if text:
            announcements = utils.load_json('announcements.json')
            new_announcement = {
                "id": str(uuid.uuid4()),
                "text": text
            }
            announcements.append(new_announcement)
            utils.save_json('announcements.json', announcements)
            flash('Announcement added successfully!', 'success')
        return redirect(url_for('manage_announcements'))
        
    announcements = utils.load_json('announcements.json')
    return render_template('admin/manage_announcements.html', announcements=announcements)

@app.route('/admin/announcements/delete/<id>')
@login_required
def delete_announcement(id):
    announcements = utils.load_json('announcements.json')
    announcements = [a for a in announcements if str(a.get('id')) != str(id)]
    utils.save_json('announcements.json', announcements)
    flash('Announcement deleted.', 'info')
    return redirect(url_for('manage_announcements'))

@app.route('/admin/announcements/edit/<id>', methods=['GET', 'POST'])
@login_required
def edit_announcement(id):
    announcements = utils.load_json('announcements.json')
    item = next((a for a in announcements if str(a.get('id')) == str(id)), None)
    
    if not item:
        flash('Announcement not found.', 'danger')
        return redirect(url_for('manage_announcements'))

    if request.method == 'POST':
        item['text'] = request.form.get('text')
        utils.save_json('announcements.json', announcements)
        flash('Announcement updated successfully!', 'success')
        return redirect(url_for('manage_announcements'))
        
    return render_template('admin/edit_announcement.html', item=item)

# --- Gallery Management ---
@app.route('/admin/gallery', methods=['GET', 'POST'])
@login_required
def manage_gallery():
    if request.method == 'POST':
        caption = request.form.get('caption')
        
        # Handle Image Upload
        image_filename = ""
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                image_filename = save_file_safely(file, app.config['GALLERY_FOLDER'])
        
        if image_filename:
            new_item = {
                "id": str(uuid.uuid4()),
                "caption": caption,
                "image": image_filename
            }
            
            gallery_list = utils.load_json('gallery.json')
            gallery_list.append(new_item)
            utils.save_json('gallery.json', gallery_list)
            flash('Image added to gallery!', 'success')
        else:
             flash('Please upload an image.', 'danger')
             
        return redirect(url_for('manage_gallery'))
        
    gallery_list = utils.load_json('gallery.json')
    return render_template('admin/manage_gallery.html', gallery=gallery_list)

@app.route('/admin/gallery/delete/<id>')
@login_required
def delete_gallery(id):
    gallery_list = utils.load_json('gallery.json')
    if isinstance(gallery_list, list):
        item = next((g for g in gallery_list if str(g.get('id')) == str(id)), None)
        if item and item.get('image'):
            utils.delete_file_safely(item['image'], app.config['GALLERY_FOLDER'])
        gallery_list = [g for g in gallery_list if str(g.get('id')) != str(id)]
        utils.save_json('gallery.json', gallery_list)
        flash('Image deleted.', 'info')
    else:
        flash('Failed to load gallery list.', 'danger')
    return redirect(url_for('manage_gallery'))

# --- Placement Management ---
@app.route('/admin/placements', methods=['GET', 'POST'])
@login_required
def manage_placements():
    data = utils.load_json('placements.json')
    if not data:
         data = {"stats": {}, "recruiters": [], "stories": []}

    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'update_stats':
            data['stats']['percentage'] = request.form.get('percentage')
            data['stats']['highest_package'] = request.form.get('highest_package')
            data['stats']['recruiters_count'] = request.form.get('recruiters_count')
            flash('Stats updated!', 'success')
            
        elif action == 'update_recruiters':
            recruiters_str = request.form.get('recruiters')
            data['recruiters'] = [r.strip() for r in recruiters_str.split(',')]
            flash('Recruiters list updated!', 'success')
            
        elif action == 'add_story':
            # Handle Image Upload
            image_filename = ""
            if 'image' in request.files:
                file = request.files['image']
                if file and file.filename != '':
                    image_filename = save_file_safely(file, app.config['PLACEMENTS_FOLDER'])

            new_story = {
                "id": str(uuid.uuid4()),
                "name": request.form.get('name'),
                "company": request.form.get('company'),
                "package": request.form.get('package'),
                "quote": request.form.get('quote'),
                "branch": request.form.get('branch', ''),
                "batch": request.form.get('batch', ''),
                "image": image_filename if image_filename else "https://via.placeholder.com/100"
            }
            if 'stories' not in data: data['stories'] = []
            data['stories'].append(new_story)
            flash('Success story added!', 'success')
            
        utils.save_json('placements.json', data)
        return redirect(url_for('manage_placements'))
        
    return render_template('admin/manage_placements.html', data=data)

@app.route('/admin/placements/delete_story/<id>')
@login_required
def delete_story(id):
    data = utils.load_json('placements.json')
    if isinstance(data, dict) and 'stories' in data:
        story = next((s for s in data['stories'] if str(s.get('id')) == str(id)), None)
        if story and story.get('image'):
            utils.delete_file_safely(story['image'], app.config['PLACEMENTS_FOLDER'])
        data['stories'] = [s for s in data['stories'] if str(s.get('id')) != str(id)]
        utils.save_json('placements.json', data)
        flash('Story deleted.', 'info')
    return redirect(url_for('manage_placements'))

@app.route('/admin/placements/edit_story/<id>', methods=['GET', 'POST'])
@login_required
def edit_story(id):
    data = utils.load_json('placements.json')
    if 'stories' not in data:
        flash('No stories found.', 'danger')
        return redirect(url_for('manage_placements'))
        
    story = next((s for s in data['stories'] if str(s.get('id')) == str(id)), None)
    
    if not story:
        flash('Story not found.', 'danger')
        return redirect(url_for('manage_placements'))
        
    if request.method == 'POST':
        story['name'] = request.form.get('name')
        story['company'] = request.form.get('company')
        story['package'] = request.form.get('package')
        story['branch'] = request.form.get('branch', '')
        story['batch'] = request.form.get('batch', '')
        story['quote'] = request.form.get('quote')
        
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                story['image'] = save_file_safely(file, app.config['PLACEMENTS_FOLDER'])

        utils.save_json('placements.json', data)
        flash('Success story updated successfully!', 'success')
        return redirect(url_for('manage_placements'))
        
    return render_template('admin/edit_placement_story.html', story=story)

@app.route('/about')
def about():
    leadership_data = utils.load_json('leadership.json')
    initial_tab = request.args.get('tab', 'overview')
    return render_template('about.html', leadership=leadership_data, initial_tab=initial_tab)

@app.route('/refund-policy')
def refund_policy():
    return render_template('refund_policy.html')

@app.route('/privacy-policy')
def privacy_policy():
    return render_template('privacy_policy.html')

# --- Leadership Management ---
@app.route('/admin/leadership', methods=['GET', 'POST'])
@login_required
def manage_leadership():
    if request.method == 'POST':
        name = request.form.get('name')
        role = request.form.get('role')
        designation = request.form.get('designation')
        message = request.form.get('message')
        
        # Handle Image Upload
        image_filename = ""
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                # Use faculty folder as they are staff/faculty essentially
                image_filename = save_file_safely(file, app.config['UPLOAD_FOLDER'])

        new_leader = {
            "id": str(uuid.uuid4()),
            "name": name,
            "role": role,
            "designation": designation,
            "message": message,
            "image": image_filename
        }
        
        leadership_list = utils.load_json('leadership.json')
        leadership_list.append(new_leader)
        utils.save_json('leadership.json', leadership_list)
        flash('Leadership profile added!', 'success')
        return redirect(url_for('manage_leadership'))
        
    leadership_list = utils.load_json('leadership.json')
    return render_template('admin/manage_leadership.html', leadership=leadership_list)

@app.route('/admin/leadership/delete/<id>')
@login_required
def delete_leadership(id):
    leadership_list = utils.load_json('leadership.json')
    if isinstance(leadership_list, list):
        leader = next((l for l in leadership_list if str(l.get('id')) == str(id)), None)
        if leader and leader.get('image'):
            utils.delete_file_safely(leader['image'], app.config['UPLOAD_FOLDER'])
        leadership_list = [l for l in leadership_list if str(l.get('id')) != str(id)]
        utils.save_json('leadership.json', leadership_list)
        flash('Leadership profile deleted.', 'info')
    return redirect(url_for('manage_leadership'))

@app.route('/admin/leadership/edit/<id>', methods=['GET', 'POST'])
@login_required
def edit_leadership(id):
    leadership_list = utils.load_json('leadership.json')
    leader = next((l for l in leadership_list if l['id'] == id), None)
    
    if not leader:
        flash('Leadership profile not found.', 'danger')
        return redirect(url_for('manage_leadership'))

    if request.method == 'POST':
        leader['name'] = request.form.get('name')
        leader['role'] = request.form.get('role')
        leader['designation'] = request.form.get('designation')
        leader['message'] = request.form.get('message')
        
        # Handle Image Upload - Only update if a new file is provided
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                leader['image'] = save_file_safely(file, app.config['UPLOAD_FOLDER'])

        utils.save_json('leadership.json', leadership_list)
        flash('Leadership details updated successfully!', 'success')
        return redirect(url_for('manage_leadership'))
        
    return render_template('admin/edit_leadership.html', leader=leader)

@app.route('/departments')
def departments():
    departments_list = utils.load_json('departments.json')
    return render_template('departments.html', departments=departments_list)

@app.route('/department/<dept_id>')
def department_detail(dept_id):
    departments_list = utils.load_json('departments.json')
    dept = next((d for d in departments_list if d['id'] == dept_id), None)

    # Support dedicated Diploma (Polytechnic) branch pages
    diploma_branches = {
        'poly-civil': {
            'name': 'Diploma in Civil Engineering (Polytechnic)',
            'icon': 'fas fa-drafting-compass',
            'tagline': '"Practical Infrastructure & Construction Excellence"',
            'intake': '45 Seats (30 Regular + 15 Working Prof.)',
            'description': (
                'The Diploma in Civil Engineering (Polytechnic) offers 3-year hands-on technical education '
                'with 30 Regular seats and 15 Working Professional seats. Students gain practical proficiency '
                'in surveying, construction materials testing, structural drafting, and sustainable site supervision.'
            ),
            'related_dept_id': 'civil',
        },
        'poly-ee': {
            'name': 'Diploma in Electrical Engineering (Polytechnic)',
            'icon': 'fas fa-plug',
            'tagline': '"Powering Industry with Practical Electrical Skills"',
            'intake': '60 Regular Seats',
            'description': (
                'The Diploma in Electrical Engineering (Polytechnic) provides 3-year practical training '
                'with 60 Regular seats, focusing on electrical machines, circuits, power distribution, '
                'industrial automation, and maintenance engineering.'
            ),
            'related_dept_id': 'ee',
        },
        'poly-mech': {
            'name': 'Diploma in Mechanical Engineering (Polytechnic)',
            'icon': 'fas fa-tools',
            'tagline': '"Hands-On Workshop & Manufacturing Excellence"',
            'intake': '90 Seats (60 Regular + 30 Working Prof.)',
            'description': (
                'The Diploma in Mechanical Engineering (Polytechnic) delivers 3-year skill-oriented education '
                'with 60 Regular seats and 30 Working Professional seats, covering workshop technology, '
                'manufacturing processes, thermodynamics, CAD fundamentals, and automobile systems.'
            ),
            'base_dept_id': 'poly',
            'related_dept_id': 'mech',
            'faculty_dept': 'Polytechnic (Diploma)',
        },
        'wp-btech-mech': {
            'name': 'B.Tech in Mechanical Engineering (Working Professional)',
            'icon': 'fas fa-briefcase',
            'tagline': '"Flexible Degree Program for Working Professionals"',
            'intake': '15 Seats',
            'description': (
                'The B.Tech in Mechanical Engineering (Working Professional) program is a specialized '
                'AICTE-approved batch with 15 seats designed for working professionals seeking to advance '
                'their careers in manufacturing, thermodynamics, CAD/CAM, and industrial engineering.'
            ),
            'base_dept_id': 'mech',
            'related_dept_id': 'mech',
            'faculty_dept': 'Mechanical Engineering',
        },
        'wp-poly-mech': {
            'name': 'Diploma in Mechanical Engineering (Working Professional)',
            'icon': 'fas fa-user-tie',
            'tagline': '"Skill Upgradation for Industry Professionals"',
            'intake': '30 Seats',
            'description': (
                'The Diploma in Mechanical Engineering (Working Professional) batch offers 30 seats '
                'with flexible scheduling for working technicians and industry personnel to earn an '
                'AICTE-approved Polytechnic diploma while continuing their employment.'
            ),
            'base_dept_id': 'poly',
            'related_dept_id': 'mech',
            'faculty_dept': 'Polytechnic (Diploma)',
        },
        'wp-poly-civil': {
            'name': 'Diploma in Civil Engineering (Working Professional)',
            'icon': 'fas fa-hard-hat',
            'tagline': '"Advancing Infrastructure Careers for Working Professionals"',
            'intake': '15 Seats',
            'description': (
                'The Diploma in Civil Engineering (Working Professional) batch offers 15 seats '
                'tailored for working site supervisors and construction professionals looking to earn '
                'an AICTE-approved Polytechnic qualification in civil engineering.'
            ),
            'base_dept_id': 'poly',
            'related_dept_id': 'civil',
            'faculty_dept': 'Polytechnic (Diploma)',
        },
    }

    if not dept and dept_id in diploma_branches:
        branch_meta = diploma_branches[dept_id]
        base_dept = next((d for d in departments_list if d['id'] == branch_meta.get('base_dept_id', 'poly')), None)
        related_dept = next((d for d in departments_list if d['id'] == branch_meta['related_dept_id']), None)
        if base_dept:
            if related_dept and related_dept['id'] != base_dept['id']:
                merged_labs = list(related_dept.get('labs', [])) + list(base_dept.get('labs', []))
            else:
                merged_labs = list(base_dept.get('labs', []))
            dept = {
                **base_dept,
                'id': dept_id,
                'name': branch_meta['name'],
                'icon': branch_meta['icon'],
                'tagline': branch_meta['tagline'],
                'intake': branch_meta['intake'],
                'description': branch_meta['description'],
                'labs': merged_labs,
            }

    if not dept:
        flash('Department not found.', 'danger')
        return redirect(url_for('departments'))

    # Get faculty for this department
    faculty_list = utils.load_json('faculty.json')
    if dept_id in diploma_branches:
        target_dept_name = diploma_branches[dept_id].get('faculty_dept', dept['name'])
    elif dept_id.startswith('poly'):
        target_dept_name = 'Polytechnic (Diploma)'
    else:
        target_dept_name = dept['name']
    dept_faculty = [f for f in faculty_list if f.get('department') == target_dept_name or f.get('department') == dept['id'].upper()]

    # Get placement stories for this department (filtering by branch matching)
    placement_data = utils.load_json('placements.json')
    dept_placements = [s for s in placement_data.get('stories', []) if s.get('branch') == dept['id'].upper() or s.get('branch') == dept['name'] or s.get('branch') == target_dept_name]

    return render_template('department_detail.html', dept=dept, faculty=dept_faculty, placements=dept_placements)

@app.route('/departments/<dept_id>/labs')
def department_labs(dept_id):
    return redirect(url_for('department_detail', dept_id=dept_id) + "#labs")

# --- Departments Management ---
@app.route('/admin/departments', methods=['GET', 'POST'])
@login_required
def manage_departments():
    if request.method == 'POST':
        # Basic fields
        dept_id = request.form.get('id')
        name = request.form.get('name')
        icon = request.form.get('icon')
        theme_color = request.form.get('theme_color')
        tagline = request.form.get('tagline')
        intake = request.form.get('intake')
        description = request.form.get('description')
        vision = request.form.get('vision')
        mission = request.form.get('mission')
        
        # HOD fields
        hod_name = request.form.get('hod_name')
        hod_role = request.form.get('hod_role')
        hod_quote = request.form.get('hod_quote')
        
        # Handle HOD Image Upload
        hod_image_filename = ""
        if 'hod_image' in request.files:
            file = request.files['hod_image']
            if file and file.filename != '':
                hod_image_filename = save_file_safely(file, app.config['UPLOAD_FOLDER'])

        # Construct new department object
        new_dept = {
            "id": dept_id if dept_id else str(uuid.uuid4()), # Use provided ID or generate one
            "name": name,
            "icon": icon,
            "theme_color": theme_color,
            "tagline": tagline,
            "intake": int(request.form.get('intake') or 0),
            "description": description,
            "vision": vision,
            "mission": mission,
            "labs": [], # Labs can be added separately or parsed from a complex form if needed. For now, empty or basic.
            "hod": {
                "name": hod_name,
                "role": hod_role,
                "quote": hod_quote,
                "image": hod_image_filename if hod_image_filename else ""
            }
        }
        
        departments_list = utils.load_json('departments.json')
        # Check if ID exists to avoid duplicates if user manually typed it? 
        # For simplicity, just append. If we wanted update, we'd check ID.
        departments_list.append(new_dept)
        utils.save_json('departments.json', departments_list)
        flash('Department added successfully!', 'success')
        return redirect(url_for('manage_departments'))

    departments_list = utils.load_json('departments.json')
    return render_template('admin/manage_departments.html', departments=departments_list)

@app.route('/admin/departments/edit/<dept_id>', methods=['GET', 'POST'])
@login_required
def edit_department(dept_id):
    departments_list = utils.load_json('departments.json')
    dept = next((d for d in departments_list if d['id'] == dept_id), None)
    
    if not dept:
        flash('Department not found.', 'danger')
        return redirect(url_for('manage_departments'))

    if request.method == 'POST':
        dept['name'] = request.form.get('name')
        dept['icon'] = request.form.get('icon')
        dept['theme_color'] = request.form.get('theme_color')
        dept['tagline'] = request.form.get('tagline')
        dept['intake'] = int(request.form.get('intake') or 0)
        dept['description'] = request.form.get('description')
        dept['vision'] = request.form.get('vision')
        dept['mission'] = request.form.get('mission')
        
        # HOD fields
        dept['hod']['name'] = request.form.get('hod_name')
        dept['hod']['role'] = request.form.get('hod_role')
        dept['hod']['quote'] = request.form.get('hod_quote')
        
        # Handle HOD Image Upload
        if 'hod_image' in request.files:
            file = request.files['hod_image']
            if file and file.filename != '':
                dept['hod']['image'] = save_file_safely(file, app.config['UPLOAD_FOLDER'])

        # Handle Labs (Parsed from dynamic form fields)
        lab_names = request.form.getlist('lab_name[]')
        lab_icons = request.form.getlist('lab_icon[]')
        lab_colors = request.form.getlist('lab_color[]')
        lab_descriptions = request.form.getlist('lab_description[]')
        lab_existing_imgs = request.form.getlist('lab_existing_image[]')
        lab_files = request.files.getlist('lab_image[]')
        
        new_labs = []
        # In multi-file upload, empty inputs are still sent. We need to match by index.
        # However, browsers sometimes skip empty file inputs or send empty objects.
        # A safer way is to check the length of lab_names and iterate.
        for i in range(len(lab_names)):
            if lab_names[i].strip():
                lab_img = lab_existing_imgs[i] if i < len(lab_existing_imgs) else ""
                
                # Check if a new file was uploaded for this specific index
                if i < len(lab_files):
                    file = lab_files[i]
                    if file and file.filename != '':
                        lab_img = save_file_safely(file, app.config['LABS_FOLDER'])
                
                new_labs.append({
                    "name": lab_names[i],
                    "icon": lab_icons[i] if i < len(lab_icons) else "fas fa-flask",
                    "color": lab_colors[i] if i < len(lab_colors) else "#666",
                    "image": lab_img,
                    "description": lab_descriptions[i] if i < len(lab_descriptions) else ""
                })
        dept['labs'] = new_labs

        utils.save_json('departments.json', departments_list)
        flash('Department details updated successfully!', 'success')
        return redirect(url_for('manage_departments'))
        
    return render_template('admin/edit_department.html', dept=dept)

@app.route('/admin/departments/delete/<dept_id>')
@login_required
def delete_department(dept_id):
    departments_list = utils.load_json('departments.json')
    departments_list = [d for d in departments_list if str(d.get('id')) != str(dept_id)]
    utils.save_json('departments.json', departments_list)
    flash('Department deleted.', 'info')
    return redirect(url_for('manage_departments'))

@app.route('/facilities')
def facilities():
    facilities_list = utils.load_json('facilities.json')
    return render_template('facilities.html', facilities=facilities_list)

@app.route('/library')
def library():
    library_data = utils.load_json('library.json')
    return render_template('library.html', library=library_data)

# --- Facilities Management ---
@app.route('/admin/facilities', methods=['GET', 'POST'])
@login_required
def manage_facilities():
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        icon = request.form.get('icon')
        
        # Handle Image Upload
        image_filename = ""
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                image_filename = save_file_safely(file, app.config['FACILITIES_FOLDER'])
        
        new_facility = {
            "id": str(uuid.uuid4()),
            "name": name,
            "description": description,
            "icon": icon,
            "image": image_filename
        }
        
        facilities_list = utils.load_json('facilities.json')
        facilities_list.append(new_facility)
        utils.save_json('facilities.json', facilities_list)
        flash('Facility added successfully!', 'success')
        return redirect(url_for('manage_facilities'))
        
    facilities_list = utils.load_json('facilities.json')
    return render_template('admin/manage_facilities.html', facilities=facilities_list)

@app.route('/admin/facilities/delete/<id>')
@login_required
def delete_facility(id):
    facilities = utils.load_json('facilities.json')
    if isinstance(facilities, list):
        fac = next((f for f in facilities if str(f.get('id')) == str(id)), None)
        if fac and fac.get('image'):
            utils.delete_file_safely(fac['image'], app.config['FACILITIES_FOLDER'])
        facilities = [f for f in facilities if str(f.get('id')) != str(id)]
        utils.save_json('facilities.json', facilities)
        flash('Facility removed.', 'success')
    return redirect(url_for('manage_facilities'))

# --- Academics Management ---
@app.route('/admin/academics', methods=['GET', 'POST'])
@login_required
def manage_academics():
    academics_data = utils.load_json('academics.json')
    
    if request.method == 'POST':
        form_type = request.form.get('form_type')
        
        if form_type == 'event':
            semester = request.form.get('semester', 'even')
            new_event = {
                "id": str(uuid.uuid4()),
                "activity": request.form.get('activity'),
                "date_final": request.form.get('date_final', '-'),
                "date_third": request.form.get('date_third', '-'),
                "date_second": request.form.get('date_second', '-'),
                "category": request.form.get('category'),
                "badge_class": request.form.get('badge_class')
            }
            if 'calendar_' + semester not in academics_data:
                academics_data['calendar_' + semester] = []
            academics_data['calendar_' + semester].append(new_event)
            flash(f'Academic event added to {semester} semester!', 'success')
            
        elif form_type == 'notice':
            new_notice = {
                "id": str(uuid.uuid4()),
                "title": request.form.get('title'),
                "date": request.form.get('date'),
                "content": request.form.get('content'),
                "border_color": request.form.get('border_color') or None
            }
            academics_data['notices'].insert(0, new_notice)
            flash('Notice board updated!', 'success')
            
        utils.save_json('academics.json', academics_data)
        return redirect(url_for('manage_academics'))
        
    return render_template('admin/manage_academics.html', academics=academics_data)

@app.route('/admin/academics/event/delete/<id>')
@login_required
def delete_academic_event(id):
    academics_data = utils.load_json('academics.json')
    if 'calendar_odd' in academics_data:
        academics_data['calendar_odd'] = [e for e in academics_data['calendar_odd'] if str(e.get('id')) != str(id)]
    if 'calendar_even' in academics_data:
        academics_data['calendar_even'] = [e for e in academics_data['calendar_even'] if str(e.get('id')) != str(id)]
    utils.save_json('academics.json', academics_data)
    flash('Event removed from calendar.', 'success')
    return redirect(url_for('manage_academics'))

@app.route('/admin/academics/notice/delete/<id>')
@login_required
def delete_academic_notice(id):
    academics_data = utils.load_json('academics.json')
    academics_data['notices'] = [n for n in academics_data['notices'] if str(n.get('id')) != str(id)]
    utils.save_json('academics.json', academics_data)
    flash('Notice removed from feed.', 'success')
    return redirect(url_for('manage_academics'))

@app.route('/activities')
def activities():
    activities_list = utils.load_json('activities.json')
    # Sort by date descending
    activities_list.sort(key=lambda x: x.get('date', ''), reverse=True)
    return render_template('activities.html', activities=activities_list)

@app.route('/governance')
def governance():
    governance_data = utils.load_json('governance.json')
    return render_template('governance.html', governance=governance_data)

@app.route('/governance/iqac')
def governance_iqac():
    return render_template('iqac.html')

@app.route('/governance/iic')
def governance_iic():
    return render_template('iic.html')

@app.route('/governance/iiit')
def governance_iiit():
    return render_template('iiit.html')

@app.route('/governance/nss')
def governance_nss():
    activities_list = utils.load_json('activities.json')
    # Filter for NSS activities
    nss_activities = [a for a in activities_list if a.get('category') == 'nss']
    return render_template('nss.html', activities=nss_activities)

@app.route('/committees')
def committees():
    committees_data = utils.load_json('committees.json')
    disclosures = utils.load_json('disclosures.json')
    return render_template('committees.html', committee_categories=committees_data, disclosures=disclosures)

@app.route('/governance/women-redressal')
def online_women_redressal():
    committees_data = utils.load_json('committees.json')
    # Find the Women Redressal Committee in the Student Welfare category
    student_welfare = committees_data.get('Student Welfare', [])
    committee = next((c for c in student_welfare if "Women Redressal" in c.get('name', '')), None)
    return render_template('online_women_redressal.html', committee=committee)

@app.route('/news')
def news():
    news_items = utils.load_json('news.json')
    # Sort news by date if possible (assuming date format is consistent)
    return render_template('news.html', news=news_items)

# --- SIRT-Style Expanded Routes ---
@app.route('/academics/programs')
def academic_programs():
    v2_content = utils.load_json('portal_v2_content.json')
    return render_template('academics/programs.html', content=v2_content.get('academics', {}).get('programs', {}))

@app.route('/academics/teaching-methodologies')
def innovative_teaching():
    v2_content = utils.load_json('portal_v2_content.json')
    return render_template('academics/innovative_teaching.html', content=v2_content.get('academics', {}).get('teaching_methodologies', {}))

@app.route('/academics/rules-regulations')
def rules_regulations():
    v2_content = utils.load_json('portal_v2_content.json')
    return render_template('academics/rules_regulations.html', content=v2_content.get('academics', {}).get('rules_regulations', {}))

@app.route('/placements/overview')
def placement_overview():
    v2_content = utils.load_json('portal_v2_content.json')
    placement_data = utils.load_json('placements.json')
    return render_template('placements/overview.html', 
                           intro=v2_content.get('placements', {}).get('introduction'),
                           data=placement_data)

@app.route('/placements/edc')
def placement_edc():
    v2_content = utils.load_json('portal_v2_content.json')
    return render_template('placements/edc.html', content=v2_content.get('placements', {}).get('edc_cell', {}))

@app.route('/placements/alumni')
def placement_alumni():
    v2_content = utils.load_json('portal_v2_content.json')
    return render_template('placements/alumni.html', content=v2_content.get('placements', {}).get('alumni', {}))

# --- SIRT-Style Admin Management ---
@app.route('/admin/manage/portal-content', methods=['GET', 'POST'])
@login_required
def manage_portal_v2():
    if request.method == 'POST':
        # Simple JSON-based update for now
        updated_content = request.form.get('content_json')
        try:
            import json
            data = json.loads(updated_content)
            utils.save_json('portal_v2_content.json', data)
            flash('Portal content updated successfully!', 'success')
        except Exception as e:
            flash(f'Error updating content: {str(e)}', 'danger')
        return redirect(url_for('manage_portal_v2'))
        
    v2_content = utils.load_json('portal_v2_content.json')
    import json
    content_str = json.dumps(v2_content, indent=4)
    return render_template('admin/manage_portal_v2.html', content_json=content_str)

@app.route('/admin/activities', methods=['GET', 'POST'])
@login_required
def manage_activities():
    if request.method == 'POST':
        title = request.form.get('title')
        category = request.form.get('category')
        description = request.form.get('description')
        date = request.form.get('date')
        image_file = request.files.get('image')
        
        if not title or not category:
            flash('Title and Category are required.', 'danger')
            return redirect(url_for('manage_activities'))
            
        activities_list = utils.load_json('activities.json')
        
        filename = ""
        if image_file and image_file.filename != '':
            filename = save_file_safely(image_file, app.config['ACTIVITIES_FOLDER'])
            
        new_activity = {
            "id": str(uuid.uuid4()),
            "title": title,
            "category": category,
            "description": description,
            "date": date,
            "image": filename
        }
        
        activities_list.append(new_activity)
        utils.save_json('activities.json', activities_list)
        flash('Activity added successfully!', 'success')
        return redirect(url_for('manage_activities'))
        
    activities_list = utils.load_json('activities.json')
    activities_list.sort(key=lambda x: x.get('date', ''), reverse=True)
    return render_template('admin/manage_activities.html', activities=activities_list)

@app.route('/admin/activities/delete/<id>')
@login_required
def delete_activity(id):
    activities_list = utils.load_json('activities.json')
    if isinstance(activities_list, list):
        act = next((a for a in activities_list if str(a.get('id')) == str(id)), None)
        if act and act.get('image'):
            utils.delete_file_safely(act['image'], app.config['ACTIVITIES_FOLDER'])
        activities_list = [a for a in activities_list if str(a.get('id')) != str(id)]
        utils.save_json('activities.json', activities_list)
        flash('Activity deleted successfully!', 'success')
    return redirect(url_for('manage_activities'))

# --- Governance Management ---
@app.route('/admin/governance', methods=['GET', 'POST'])
@login_required
def manage_governance():
    if request.method == 'POST':
        name = request.form.get('name')
        full_name = request.form.get('full_name')
        type_body = request.form.get('type')
        description = request.form.get('description')
        website = request.form.get('website')
        
        # Handle Logo Upload
        logo_filename = ""
        if 'logo' in request.files:
            file = request.files['logo']
            if file and file.filename != '':
                # Ensure governance folder exists in static
                gov_folder = os.path.join('static', 'images', 'governance')
                logo_filename = save_file_safely(file, gov_folder)

        new_body = {
            "id": str(uuid.uuid4()),
            "name": name,
            "full_name": full_name,
            "type": type_body,
            "description": description,
            "logo": logo_filename,
            "website": website
        }
        
        governance_list = utils.load_json('governance.json')
        governance_list.append(new_body)
        utils.save_json('governance.json', governance_list)
        flash('Governing body added successfully!', 'success')
        return redirect(url_for('manage_governance'))
        
    governance_list = utils.load_json('governance.json')
    return render_template('admin/manage_governance.html', governance=governance_list)

@app.route('/admin/governance/delete/<id>')
@login_required
def delete_governance(id):
    governance_list = utils.load_json('governance.json')
    if isinstance(governance_list, list):
        gov = next((g for g in governance_list if str(g.get('id')) == str(id)), None)
        if gov and gov.get('logo'):
            utils.delete_file_safely(gov['logo'], os.path.join('static', 'images', 'governance'))
        governance_list = [g for g in governance_list if str(g.get('id')) != str(id)]
        utils.save_json('governance.json', governance_list)
        flash('Governing body removed successfully.', 'info')
    return redirect(url_for('manage_governance'))

@app.route('/admin/activities/edit/<id>', methods=['GET', 'POST'])
@login_required
def edit_activity(id):
    activities_list = utils.load_json('activities.json')
    activity = next((a for a in activities_list if a['id'] == id), None)
    
    if not activity:
        flash('Activity not found.', 'danger')
        return redirect(url_for('manage_activities'))
        
    if request.method == 'POST':
        activity['title'] = request.form.get('title')
        activity['category'] = request.form.get('category')
        activity['description'] = request.form.get('description')
        activity['date'] = request.form.get('date')
        
        image_file = request.files.get('image')
        if image_file and image_file.filename != '':
            filename = save_file_safely(image_file, app.config['ACTIVITIES_FOLDER'])
            activity['image'] = filename
            
        utils.save_json('activities.json', activities_list)
        flash('Activity updated successfully!', 'success')
        return redirect(url_for('manage_activities'))
        
    return render_template('admin/edit_activity.html', activity=activity)

@app.route('/contact')
def contact():
    return render_template('contact.html')

@app.route('/academics')
def academics():
    academics_data = utils.load_json('academics.json')
    active_sem = request.args.get('sem', 'even')
    return render_template('academics.html', academics=academics_data, active_sem=active_sem)

@app.route('/faculty')
def faculty():
    filter_type = request.args.get('filter')
    faculty_list = utils.load_json('faculty.json')
    
    if filter_type == 'hod':
        # Show only HODs
        faculty_list = [f for f in faculty_list if str(f.get('role')).upper() == 'HOD']
    
    # Group by department using helper
    grouped_faculty = utils.get_faculty_by_dept(faculty_list)
    return render_template('faculty.html', grouped_faculty=grouped_faculty, filter_type=filter_type)

@app.route('/sc-st-committee')
def sc_st_committee():
    all_committees = utils.load_json('committees.json')
    committee_data = None
    for category in all_committees.values():
        for comm in category:
            if "SC/ST" in comm['name']:
                committee_data = comm
                break
    
    disclosures = utils.load_json('disclosures.json')
    pdf_filename = disclosures.get('sc_st_pdf', '')
    
    return render_template('sc_st_committee.html', committee=committee_data, pdf_filename=pdf_filename)

@app.route('/icc-committee')
def icc_committee():
    all_committees = utils.load_json('committees.json')
    committee_data = None
    for category in all_committees.values():
        for comm in category:
            if "Internal Complaint" in comm['name'] or "ICC" in comm['name']:
                committee_data = comm
                break
    
    disclosures = utils.load_json('disclosures.json')
    pdf_filename = disclosures.get('icc_pdf', '')
    
    return render_template('icc_committee.html', committee=committee_data, pdf_filename=pdf_filename)

@app.route('/public-disclosure')
def public_disclosure():
    disclosures = utils.load_json('disclosures.json')
    public_docs = disclosures.get('public_docs', [])
    return render_template('public_disclosure.html', public_docs=public_docs)

@app.route('/mandatory-disclosure')
def mandatory_disclosure():
    disclosures = utils.load_json('disclosures.json')
    md_data = utils.load_json('mandatory_disclosure_content.json')
    filename = disclosures.get('mandatory_pdf', 'Mandatory_Disclosure_2025-26_1.pdf')
    grievance_faculty_pdf = disclosures.get('grievance_faculty_pdf', '')
    return render_template('mandatory_disclosure.html', md_filename=filename, md_data=md_data, grievance_faculty_pdf=grievance_faculty_pdf)

@app.route('/principal-desk')
def principal_desk():
    faculty_list = utils.load_json('faculty.json')
    # Principal is Dr. P. J. Shah. Specifically fetch by known ID, or strictly match "Principal" standalone designation.
    principal = next((f for f in faculty_list if f.get('id') == 'principal_001' or f.get('role') == 'Principal' or f.get('designation') == 'Principal'), None)

    return render_template('principal_desk.html', principal=principal)

@app.route('/vice-principal-desk')
def vice_principal_desk():
    faculty_list = utils.load_json('faculty.json')
    # Fetch Shashank Mane strictly by his mapped ID or designation
    vp = next((f for f in faculty_list if f.get('id') == '5d9b47b5-f1c0-4923-8cb4-f5ed1bc46de0' or "Vice-Principal" in (f.get('designation') or "")), None)

    return render_template('vice_principal_desk.html', vice_principal=vp)

@app.route('/faculty/<id>')
def faculty_detail(id):
    faculty_list = utils.load_json('faculty.json')
    faculty_member = next((f for f in faculty_list if f['id'] == id), None)
    
    if not faculty_member:
        flash('Faculty member not found.', 'danger')
        return redirect(url_for('faculty'))
        
    return render_template('faculty_detail.html', faculty=faculty_member)

@app.route('/placement')
def placement():
    data = utils.load_json('placements.json')
    return render_template('placement.html', data=data)

@app.route('/gallery')
def gallery():
    return redirect(url_for('activities'))

@app.route('/admission')
def admission():
    return render_template('admission.html')

@app.route('/upload_faculty', methods=['GET', 'POST'])
@login_required
@limiter.limit("10 per hour")
def upload_faculty():
    if request.method == 'POST':
        # check if the post request has the file part
        if 'file' not in request.files:
            flash('No file part', 'danger')
            return redirect(request.url)
        file = request.files['file']
        custom_name = request.form.get('filename')
        
        if file.filename == '':
            flash('No selected file', 'danger')
            return redirect(request.url)
            
        if file:
            # Use custom name if provided, else original filename
            image_filename = save_file_safely(file, app.config['UPLOAD_FOLDER'])
            flash(f'Image uploaded successfully!', 'success')
            return redirect(url_for('upload_faculty'))
            
    return render_template('upload_faculty.html')

# --- Affiliations & Approvals ---
@app.route('/affiliations')
def affiliations():
    affiliations_list = utils.load_json('affiliations.json')
    return render_template('affiliations.html', affiliations=affiliations_list)

@app.route('/admin/affiliations', methods=['GET', 'POST'])
@login_required
def manage_affiliations():
    if request.method == 'POST':
        title = request.form.get('title')
        file = request.files.get('pdf_file')
        
        if file and file.filename != '' and title:
            # Reusing save_file_safely for PDF
            pdf_url = save_file_safely(file, app.config['DOCS_FOLDER'])
            
            if pdf_url:
                affiliations_list = utils.load_json('affiliations.json')
                new_doc = {
                    "id": str(uuid.uuid4()),
                    "title": title,
                    "filename": pdf_url,
                    "date_added": utils.get_current_date() if hasattr(utils, 'get_current_date') else "2024-04-12"
                }
                affiliations_list.append(new_doc)
                utils.save_json('affiliations.json', affiliations_list)
                flash('Document uploaded successfully!', 'success')
            else:
                flash('Failed to upload document.', 'danger')
        else:
            flash('Title and PDF file are required.', 'warning')
            
        return redirect(url_for('manage_affiliations'))
        
    affiliations_list = utils.load_json('affiliations.json')
    return render_template('admin/manage_affiliations.html', affiliations=affiliations_list)

@app.route('/admin/disclosures', methods=['GET', 'POST'])
@login_required
def manage_disclosures():
    disclosures = utils.load_json('disclosures.json')
    if not disclosures:
        disclosures = {"mandatory_pdf": "", "public_docs": []}
    if 'public_docs' not in disclosures:
        disclosures['public_docs'] = []

    if request.method == 'POST':
        type = request.form.get('type')
        title = request.form.get('title', 'Public Document')
        file = request.files.get('pdf_file')
        
        if file and file.filename != '':
            filename = save_file_safely(file, app.config['DOCS_FOLDER'])
            if filename:
                if type == 'mandatory':
                    disclosures["mandatory_pdf"] = filename
                    flash('Mandatory Disclosure updated!', 'success')
                elif type == 'sc_st':
                    disclosures["sc_st_pdf"] = filename
                    flash('SC/ST Committee Order updated!', 'success')
                elif type == 'icc':
                    disclosures["icc_pdf"] = filename
                    flash('ICC Committee Order updated!', 'success')
                elif type == 'grievance_faculty':
                    disclosures["grievance_faculty_pdf"] = filename
                    flash('Faculty Grievance Committee Order updated!', 'success')
                elif type == 'public':
                    new_doc = {
                        "id": str(uuid.uuid4()),
                        "title": title,
                        "filename": filename
                    }
                    disclosures["public_docs"].append(new_doc)
                    flash('Public Disclosure document added!', 'success')
                
                disclosures['last_updated'] = utils.get_current_date() if hasattr(utils, 'get_current_date') else "2024-04-12"
                utils.save_json('disclosures.json', disclosures)
            else:
                flash('File upload failed.', 'danger')
        else:
            flash('No file selected.', 'warning')
            
        return redirect(url_for('manage_disclosures'))

    return render_template('admin/manage_disclosures.html', disclosures=disclosures)

@app.route('/admin/disclosures/delete-public/<id>')
@login_required
def delete_public_disclosure(id):
    disclosures = utils.load_json('disclosures.json')
    if disclosures and 'public_docs' in disclosures:
        disclosures['public_docs'] = [doc for doc in disclosures['public_docs'] if doc['id'] != id]
        utils.save_json('disclosures.json', disclosures)
        flash('Document deleted successfully.', 'success')
    return redirect(url_for('manage_disclosures'))

@app.route('/admin/affiliations/delete/<id>')
@login_required
def delete_affiliation(id):
    affiliations_list = utils.load_json('affiliations.json')
    affiliations_list = [a for a in affiliations_list if a['id'] != id]
    utils.save_json('affiliations.json', affiliations_list)
    flash('Document deleted.', 'info')
    return redirect(url_for('manage_affiliations'))

# --- Timetable Management ---
@app.route('/academics/timetable')
def public_timetable():
    timetable_data = utils.load_json('timetable.json')
    departments_list = utils.load_json('departments.json')
    
    # Get selected department from query param or default to first
    dept_id = request.args.get('dept', 'cse')
    current_dept = next((d for d in departments_list if d['id'] == dept_id), departments_list[0])
    current_image = timetable_data.get(dept_id, "")
    
    return render_template('timetable.html', 
                          timetable=timetable_data, 
                          departments=departments_list,
                          current_dept=current_dept,
                          current_image=current_image)

@app.route('/admin/timetable', methods=['GET', 'POST'])
@login_required
def manage_timetable():
    if request.method == 'POST':
        dept_id = request.form.get('dept_id')
        file = request.files.get('timetable_image')
        
        if file and file.filename != '' and dept_id:
            # Reusing save_file_safely for timetable images
            image_url = save_file_safely(file, app.config['TIMETABLE_FOLDER'])
            
            if image_url:
                timetable_data = utils.load_json('timetable.json')
                timetable_data[dept_id] = image_url
                utils.save_json('timetable.json', timetable_data)
                flash(f'Timetable for {dept_id.upper()} updated successfully!', 'success')
            else:
                flash('Failed to upload image.', 'danger')
        else:
            flash('Both department and image are required.', 'warning')
            
        return redirect(url_for('manage_timetable'))
        
    timetable_data = utils.load_json('timetable.json')
    departments_list = utils.load_json('departments.json')
    return render_template('admin/manage_timetable.html', 
                          timetable=timetable_data, 
                          departments=departments_list)

# --- Grievance & Feedback Facility ---
@app.route('/online-grievance')
def online_grievance():
    committees_data = utils.load_json('committees.json')
    student_welfare = committees_data.get('Student Welfare', [])
    committee = next((c for c in student_welfare if "Grievance Redressal" in c.get('name', '')), None)
    return render_template('grievance_redressal.html', committee=committee)

@app.route('/submit-grievance', methods=['POST'])
def submit_grievance():
    data = {
        "id": str(uuid.uuid4()),
        "name": request.form.get('name'),
        "phone": request.form.get('phone'),
        "email": request.form.get('email'),
        "type": request.form.get('type'),
        "description": request.form.get('description'),
        "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "status": "Pending"
    }
    
    grievances = utils.load_json('grievances.json')
    if not isinstance(grievances, list): grievances = []
    grievances.append(data)
    utils.save_json('grievances.json', grievances)

    # Email notification via SMTP
    send_grievance_email(data)
    
    flash('Your grievance has been submitted successfully and sent to the Principal.', 'success')
    return redirect(url_for('online_grievance'))

@app.route('/submit-women-redressal', methods=['POST'])
def submit_women_redressal():
    data = {
        "id": str(uuid.uuid4()),
        "name": request.form.get('name'),
        "phone": request.form.get('phone'),
        "email": request.form.get('email'),
        "type": request.form.get('type'),
        "description": request.form.get('description'),
        "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "status": "Pending"
    }

    women_redressals = utils.load_json('women_redressal.json')
    if not isinstance(women_redressals, list):
        women_redressals = []
    women_redressals.append(data)
    utils.save_json('women_redressal.json', women_redressals)

    # Email notification via SMTP
    send_women_redressal_email(data)

    flash('Your grievance has been submitted successfully and sent to the Women Redressal Committee.', 'success')
    return redirect(url_for('online_women_redressal'))

@app.route('/feedback')
def feedback():
    departments = utils.load_json('departments.json')
    faculty = utils.load_json('faculty.json')
    return render_template('feedback.html', departments=departments, faculty=faculty)

@app.route('/submit-feedback', methods=['POST'])
def submit_feedback():
    data = {
        "id": str(uuid.uuid4()),
        "student_name": request.form.get('student_name', 'Anonymous'),
        "student_id": request.form.get('student_id', ''),
        "department": request.form.get('department'),
        "teacher_name": request.form.get('teacher_name'),
        "ratings": {
            "knowledge": request.form.get('rating_knowledge'),
            "teaching": request.form.get('rating_teaching'),
            "punctuality": request.form.get('rating_punctuality'),
            "doubt_solving": request.form.get('rating_doubt_solving')
        },
        "comments": request.form.get('comments'),
        "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    }
    
    feedbacks = utils.load_json('feedback.json')
    if not isinstance(feedbacks, list): feedbacks = []
    feedbacks.append(data)
    utils.save_json('feedback.json', feedbacks)

    # Email notification via SMTP
    send_feedback_email(data)
    
    flash('Thank you for your valuable feedback!', 'success')
    return redirect(url_for('feedback'))

# --- Admin Management for Grievances & Feedback ---
@app.route('/admin/grievances')
@login_required
def manage_grievances():
    grievances = utils.load_json('grievances.json')
    return render_template('admin/manage_grievances.html', grievances=grievances)

@app.route('/admin/grievance/delete/<id>')
@login_required
def delete_grievance(id):
    grievances = utils.load_json('grievances.json')
    grievances = [g for g in grievances if g['id'] != id]
    utils.save_json('grievances.json', grievances)
    flash('Grievance deleted.', 'info')
    return redirect(url_for('manage_grievances'))

@app.route('/admin/feedback')
@login_required
def manage_feedback():
    feedbacks = utils.load_json('feedback.json')
    return render_template('admin/manage_feedback.html', feedbacks=feedbacks)

@app.route('/admin/feedback/delete/<id>')
@login_required
def delete_feedback(id):
    feedbacks = utils.load_json('feedback.json')
    feedbacks = [f for f in feedbacks if f['id'] != id]
    utils.save_json('feedback.json', feedbacks)
    flash('Feedback entry deleted.', 'info')
    return redirect(url_for('manage_feedback'))

@app.route('/examination')
def examination():
    return render_template('examination.html')

if __name__ == '__main__':
    app.run(debug=True, port=5000)
