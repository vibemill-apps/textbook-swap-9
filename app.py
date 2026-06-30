import os
from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime
import uuid

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///textbook_market.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB
app.config['UPLOAD_FOLDER'] = 'static/uploads'

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------- Database Models ----------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    tokens = db.Column(db.Integer, default=100)
    items = db.relationship('Item', backref='owner', lazy='dynamic')
    interests = db.relationship('Interest', backref='user', lazy='dynamic')

class Item(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    author = db.Column(db.String(200), default='')
    course = db.Column(db.String(100), default='')
    description = db.Column(db.Text, default='')
    price = db.Column(db.Float, default=0.0)
    is_rental = db.Column(db.Boolean, default=True)
    condition = db.Column(db.String(20), default='Good')
    location = db.Column(db.String(100), default='Main Library')
    image_filename = db.Column(db.String(200), default=None)
    status = db.Column(db.String(20), default='available')  # available, rented, sold
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    interests = db.relationship('Interest', backref='item', lazy='dynamic')

class Interest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    message = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('item.id'), nullable=False)
    __table_args__ = (db.UniqueConstraint('user_id', 'item_id', name='unique_interest'),)

# ---------- Auth ----------
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        email = request.form['email'].strip()
        password = request.form['password']
        if not username or not email or not password:
            flash('All fields required.', 'danger')
            return render_template('register.html')
        if User.query.filter_by(username=username).first():
            flash('Username taken.', 'danger')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('Email already registered.', 'danger')
            return render_template('register.html')
        user = User(
            username=username,
            email=email,
            password_hash=generate_password_hash(password)
        )
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash('Welcome! You got 100 free tokens to rent books.', 'success')
        return redirect(url_for('index'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            flash('Logged in!', 'success')
            return redirect(url_for('index'))
        flash('Invalid credentials.', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out.', 'info')
    return redirect(url_for('index'))

# ---------- Routes ----------
@app.route('/')
def index():
    query = request.args.get('q', '').strip()
    course_filter = request.args.get('course', '').strip()
    items = Item.query.filter_by(status='available')
    if query:
        items = items.filter(
            Item.title.contains(query) |
            Item.author.contains(query) |
            Item.course.contains(query) |
            Item.description.contains(query)
        )
    if course_filter:
        items = items.filter(Item.course == course_filter)
    items = items.order_by(Item.created_at.desc()).all()
    # get list of all courses for filter dropdown
    all_courses = [r[0] for r in db.session.query(Item.course).filter(Item.course != '').distinct().all()]
    return render_template('index.html', items=items, courses=sorted(all_courses), query=query, course_filter=course_filter)

@app.route('/items/<int:item_id>')
def item_detail(item_id):
    item = Item.query.get_or_404(item_id)
    interests = item.interests.order_by(Interest.created_at.desc()).all() if current_user.is_authenticated and (current_user.id == item.owner_id or current_user.id in [i.user_id for i in item.interests]) else []
    return render_template('item_detail.html', item=item, interests=interests)

@app.route('/post', methods=['GET', 'POST'])
@login_required
def post_item():
    if request.method == 'POST':
        title = request.form['title'].strip()
        author = request.form.get('author', '').strip()
        course = request.form.get('course', '').strip()
        description = request.form.get('description', '').strip()
        price = request.form.get('price', 0)
        is_rental = request.form.get('is_rental', 'true') == 'true'
        condition = request.form.get('condition', 'Good').strip()
        location = request.form.get('location', 'Main Library').strip()
        if not title:
            flash('Title is required.', 'danger')
            return render_template('post_item.html')
        image_filename = None
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename:
                allowed_extensions = {'png', 'jpg', 'jpeg', 'gif'}
                ext = file.filename.rsplit('.', 1)[-1].lower()
                if ext in allowed_extensions:
                    filename = str(uuid.uuid4()) + '.' + ext
                    file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                    image_filename = filename
                else:
                    flash('Invalid image type. Allowed: png, jpg, jpeg, gif', 'danger')
        item = Item(
            title=title,
            author=author,
            course=course,
            description=description,
            price=float(price) if price else 0.0,
            is_rental=is_rental,
            condition=condition,
            location=location,
            image_filename=image_filename,
            owner_id=current_user.id
        )
        db.session.add(item)
        db.session.commit()
        flash('Book listed successfully!', 'success')
        return redirect(url_for('item_detail', item_id=item.id))
    return render_template('post_item.html')

@app.route('/items/<int:item_id>/interest', methods=['POST'])
@login_required
def mark_interest(item_id):
    item = Item.query.get_or_404(item_id)
    if item.owner_id == current_user.id:
        flash('You cannot express interest in your own listing.', 'warning')
        return redirect(url_for('item_detail', item_id=item_id))
    existing = Interest.query.filter_by(user_id=current_user.id, item_id=item_id).first()
    if existing:
        flash('You already expressed interest!', 'info')
        return redirect(url_for('item_detail', item_id=item_id))
    message = request.form.get('message', '').strip()
    interest = Interest(user_id=current_user.id, item_id=item_id, message=message)
    db.session.add(interest)
    db.session.commit()
    flash('Interest recorded! The owner will see your message.', 'success')
    return redirect(url_for('item_detail', item_id=item_id))

@app.route('/items/<int:item_id>/mark_sold', methods=['POST'])
@login_required
def mark_sold(item_id):
    item = Item.query.get_or_404(item_id)
    if item.owner_id != current_user.id:
        flash('Only the owner can mark as sold.', 'danger')
        return redirect(url_for('item_detail', item_id=item_id))
    if item.status == 'available':
        item.status = 'sold'
        current_user.tokens += item.price if item.is_rental else item.price * 0.9
        db.session.commit()
        flash('Marked as sold! Tokens added.', 'success')
    else:
        flash('Item is already sold or rented.', 'info')
    return redirect(url_for('item_detail', item_id=item_id))

# ---------- Seed Data (first run) ----------
db.create_all()
if not Item.query.first():
    # create a default user for seed listings
    demo_user = User.query.filter_by(username='book_exchange').first()
    if not demo_user:
        demo_user = User(
            username='book_exchange',
            email='admin@bex.com',
            password_hash=generate_password_hash('demo123')
        )
        db.session.add(demo_user)
        db.session.commit()
    seed_items = [
        {
            'title': 'Introduction to Algorithms (CLRS)',
            'author': 'Cormen, Leiserson, Rivest, Stein',
            'course': 'CSE 373',
            'description': '4th edition. Hardcover, minimal highlighting. Great for algorithms class.',
            'price': 35.0,
            'is_rental': True,
            'condition': 'Good',
            'location': 'Kane Hall',
            'status': 'available',
            'owner_id': demo_user.id
        },
        {
            'title': 'Calculus: Early Transcendentals',
            'author': 'Stewart',
            'course': 'MATH 126',
            'description': '9th edition. Like new, used for one quarter. Includes online access code.',
            'price': 25.0,
            'is_rental': True,
            'condition': 'Like New',
            'location': 'Allen Library',
            'status': 'available',
            'owner_id': demo_user.id
        },
        {
            'title': 'The Elements of Statistical Learning',
            'author': 'Hastie, Tibshirani, Friedman',
            'course': 'STAT 435',
            'description': '2nd edition. Some notes in margins but fully readable.',
            'price': 40.0,
            'is_rental': False,
            'condition': 'Acceptable',
            'location': 'Odegaard Library',
            'status': 'available',
            'owner_id': demo_user.id
        },
        {
            'title': 'Designing Data-Intensive Applications',
            'author': 'Martin Kleppmann',
            'course': 'CSE 444',
            'description': 'First edition, paperback. Great condition.',
            'price': 30.0,
            'is_rental': True,
            'condition': 'Very Good',
            'location': 'Paul G. Allen Center',
            'status': 'available',
            'owner_id': demo_user.id
        },
        {
            'title': 'Linear Algebra and Its Applications',
            'author': 'Strang',
            'course': 'MATH 308',
            'description': '5th edition. Some wear on cover, pages clean.',
            'price': 20.0,
            'is_rental': True,
            'condition': 'Good',
            'location': 'Engineering Library',
            'status': 'available',
            'owner_id': demo_user.id
        },
        {
            'title': 'Biology for AP Courses',
            'author': 'OpenStax',
            'course': 'BIOL 180',
            'description': 'Free online edition but I have a printed copy for reference. Rent for the quarter!',
            'price': 15.0,
            'is_rental': True,
            'condition': 'Very Good',
            'location': 'Health Sciences Library',
            'status': 'available',
            'owner_id': demo_user.id
        }
    ]
    for data in seed_items:
        item = Item(**data)
        db.session.add(item)
    db.session.commit()

if __name__ == '__main__':
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    app.run(debug=True, host='0.0.0.0', port=5000)
