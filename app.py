# app.py
import os
import getpass
from datetime import date, timedelta

from flask import Flask, render_template, request, redirect, url_for, flash, abort
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager, login_user, logout_user, current_user, login_required, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, IntegerField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Email, NumberRange

# --- Config ---
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///library.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# --- Extensions ---
db = SQLAlchemy(app)
migrate = Migrate(app, db)
login_manager = LoginManager(app)
login_manager.login_view = "login"

# --- Models ---
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    borrows = db.relationship('Borrow', back_populates='user', cascade='all, delete-orphan')

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

class Book(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(240), nullable=False)
    author = db.Column(db.String(200), nullable=False)
    isbn = db.Column(db.String(50), unique=True, nullable=True)
    total_copies = db.Column(db.Integer, default=1, nullable=False)
    available_copies = db.Column(db.Integer, default=1, nullable=False)
    borrows = db.relationship('Borrow', back_populates='book', cascade='all, delete-orphan')

class Borrow(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    book_id = db.Column(db.Integer, db.ForeignKey('book.id'), nullable=False)
    borrow_date = db.Column(db.Date, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    return_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), default='borrowed')  # 'borrowed' or 'returned'
    fine = db.Column(db.Float, default=0.0)

    user = db.relationship('User', back_populates='borrows')
    book = db.relationship('Book', back_populates='borrows')

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- Forms ---
class RegistrationForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(3, 80)])
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired(), Length(6, 128)])
    confirm = PasswordField('Confirm', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Register')

class LoginForm(FlaskForm):
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Login')

class BookForm(FlaskForm):
    title = StringField('Title', validators=[DataRequired()])
    author = StringField('Author', validators=[DataRequired()])
    isbn = StringField('ISBN')
    total_copies = IntegerField('Total copies', validators=[DataRequired(), NumberRange(min=1)])
    submit = SubmitField('Save')

# --- Helpers ---
def admin_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return fn(*args, **kwargs)
    return wrapper

# --- Routes ---
@app.route('/')
def index():
    q = request.args.get('q', '')
    if q:
        books = Book.query.filter(
            (Book.title.ilike(f'%{q}%')) | (Book.author.ilike(f'%{q}%')) | (Book.isbn.ilike(f'%{q}%'))
        ).order_by(Book.title).all()
    else:
        books = Book.query.order_by(Book.title).all()
    return render_template('index.html', books=books, q=q)

@app.route('/register', methods=['GET','POST'])
def register():
    form = RegistrationForm()
    if form.validate_on_submit():
        if User.query.filter((User.email==form.email.data) | (User.username==form.username.data)).first():
            flash('Username or email already exists', 'warning')
            return redirect(url_for('register'))
        u = User(username=form.username.data, email=form.email.data)
        u.set_password(form.password.data)
        db.session.add(u)
        db.session.commit()
        flash('Registered! Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html', form=form)

@app.route('/login', methods=['GET','POST'])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        u = User.query.filter_by(email=form.email.data).first()
        if u and u.check_password(form.password.data):
            login_user(u)
            flash('Logged in', 'success')
            return redirect(url_for('index'))
        flash('Invalid credentials', 'danger')
    return render_template('login.html', form=form)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out', 'info')
    return redirect(url_for('index'))

@app.route('/book/add', methods=['GET','POST'])
@login_required
@admin_required
def add_book():
    form = BookForm()
    if form.validate_on_submit():
        b = Book(
            title=form.title.data,
            author=form.author.data,
            isbn=form.isbn.data or None,
            total_copies=form.total_copies.data,
            available_copies=form.total_copies.data
        )
        db.session.add(b)
        db.session.commit()
        flash('Book added', 'success')
        return redirect(url_for('index'))
    return render_template('add_book.html', form=form)

@app.route('/book/<int:book_id>')
def view_book(book_id):
    b = Book.query.get_or_404(book_id)
    return render_template('book_detail.html', book=b)

@app.route('/book/<int:book_id>/borrow', methods=['POST'])
@login_required
def borrow_book(book_id):
    b = Book.query.get_or_404(book_id)
    if b.available_copies < 1:
        flash('No copies available', 'warning')
        return redirect(url_for('view_book', book_id=book_id))
    # basic rule: one copy per user per book at a time
    existing = Borrow.query.filter_by(user_id=current_user.id, book_id=b.id, status='borrowed').first()
    if existing:
        flash('You already have this book borrowed', 'info')
        return redirect(url_for('view_book', book_id=book_id))
    borrow_date = date.today()
    due = borrow_date + timedelta(days=14)  # 2-week loan
    br = Borrow(user=current_user, book=b, borrow_date=borrow_date, due_date=due, status='borrowed')
    b.available_copies -= 1
    db.session.add(br)
    db.session.commit()
    flash(f'Borrowed "{b.title}" — due {due}', 'success')
    return redirect(url_for('dashboard'))

@app.route('/book/<int:book_id>/return', methods=['POST'])
@login_required
def return_book(book_id):
    # find borrow record
    br = Borrow.query.filter_by(user_id=current_user.id, book_id=book_id, status='borrowed').first()
    if not br:
        flash('No active borrow found for this book', 'warning')
        return redirect(url_for('index'))
    br.return_date = date.today()
    br.status = 'returned'
    # fine calculation: 5 units/day overdue (example)
    if br.return_date > br.due_date:
        days = (br.return_date - br.due_date).days
        br.fine = days * 5.0
        flash(f'Book returned. Overdue by {days} days. Fine: {br.fine}', 'warning')
    else:
        flash('Book returned on time. Thank you!', 'success')
    br.book.available_copies += 1
    db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/dashboard')
@login_required
def dashboard():
    borrows = Borrow.query.filter_by(user_id=current_user.id).order_by(Borrow.borrow_date.desc()).all()
    return render_template('dashboard.html', borrows=borrows)

# --- CLI to create admin quickly ---
@app.cli.command('create-admin')
def create_admin():
    """Create an admin user (run: FLASK_APP=app.py flask create-admin)"""
    username = input('username: ').strip()
    email = input('email: ').strip()
    pw = getpass.getpass('password: ')
    if User.query.filter((User.email==email)|(User.username==username)).first():
        print("User exists")
        return
    u = User(username=username, email=email, is_admin=True)
    u.set_password(pw)
    db.session.add(u)
    db.session.commit()
    print('Admin user created.')

# --- Templates (render_template requires these files in templates/) ---
# create a "templates" folder and add base.html, index.html, register.html, login.html, add_book.html, book_detail.html, dashboard.html
# I include minimal examples in the README below.

if __name__ == '__main__':
    app.run(debug=True)
