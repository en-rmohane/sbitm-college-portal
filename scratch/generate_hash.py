from werkzeug.security import generate_password_hash

username = "SBITM_Admin_2024"
password = "SBITM_Secure_Login!99"

pwd_hash = generate_password_hash(password)
print(f"Username: {username}")
print(f"Password: {password}")
print(f"Hash: {pwd_hash}")
