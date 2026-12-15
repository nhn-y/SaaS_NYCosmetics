import os
import cloudinary
from dotenv import load_dotenv
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_mail import Mail

# Đọc file .env nằm ở thư mục gốc project
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")
load_dotenv(ENV_PATH)

# Import cấu hình sau khi đã đọc .env
from nycosmetics.config import Config

app = Flask(__name__)

# Nạp cấu hình
app.config.from_object(Config)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB/file request

db = SQLAlchemy(app)

login = LoginManager(app)
login.login_view = "user_login"
login.login_message = "Vui lòng đăng nhập để sử dụng chức năng này!"
login.login_message_category = "warning"

mail = Mail(app)

cloudinary.config(
    cloud_name=app.config["CLOUDINARY_CLOUD_NAME"],
    api_key=app.config["CLOUDINARY_API_KEY"],
    api_secret=app.config["CLOUDINARY_API_SECRET"]
)
