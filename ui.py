from flask import Blueprint, render_template

ui = Blueprint("ui", __name__, url_prefix="/ui")

@ui.get("/")
def home():
    return render_template("dashboard.html")

@ui.get("/login")
def login():
    return render_template("login.html")
