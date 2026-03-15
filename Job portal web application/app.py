import os
import requests
from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from config import config
from models import db, User, Job, Application

# Initialize Flask app
app = Flask(__name__)
app.config.from_object(config['development'])

# Initialize extensions
db.init_app(app)

# Create/migrate database tables
with app.app_context():
    db.create_all()
    # Add resume column to tables if they don't exist (for SQLite)
    try:
        from sqlalchemy import text
        
        # Migrate applications table
        result = db.session.execute(text("PRAGMA table_info(applications)"))
        columns = [row[1] for row in result]
        if 'resume' not in columns:
            db.session.execute(text("ALTER TABLE applications ADD COLUMN resume VARCHAR(500)"))
            db.session.commit()
            print("Added 'resume' column to applications table")
        
        # Migrate users table
        result = db.session.execute(text("PRAGMA table_info(users)"))
        columns = [row[1] for row in result]
        if 'resume' not in columns:
            db.session.execute(text("ALTER TABLE users ADD COLUMN resume VARCHAR(500)"))
            db.session.commit()
            print("Added 'resume' column to users table")
    except Exception as e:
        print(f"Database migration: {e}")

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please log in to access this page.'


@login_manager.user_loader
def load_user(user_id):
    """Load user by ID for Flask-Login."""
    return User.query.get(int(user_id))


# ==================== Routes ====================

@app.route('/')
def index():
    """Homepage with featured jobs and search."""
    # Get featured jobs (latest 6)
    featured_jobs = Job.query.order_by(Job.created_at.desc()).limit(6).all()
    
    # Get job counts
    total_jobs = Job.query.count()
    total_applications = Application.query.count()
    
    return render_template('index.html', 
                         featured_jobs=featured_jobs,
                         total_jobs=total_jobs,
                         total_applications=total_applications)


@app.route('/jobs')
def jobs():
    """Job listings with search and filters."""
    # Get query parameters
    search = request.args.get('search', '')
    location = request.args.get('location', '')
    job_type = request.args.get('job_type', '')
    category = request.args.get('category', '')
    page = request.args.get('page', 1, type=int)
    
    # Base query
    query = Job.query
    
    # Apply filters
    if search:
        query = query.filter(
            (Job.title.ilike(f'%{search}%')) | 
            (Job.company.ilike(f'%{search}%')) |
            (Job.description.ilike(f'%{search}%'))
        )
    
    if location:
        query = query.filter(Job.location.ilike(f'%{location}%'))
    
    if job_type:
        query = query.filter(Job.job_type == job_type)
    
    if category:
        query = query.filter(Job.category == category)
    
    # Order by creation date
    query = query.order_by(Job.created_at.desc())
    
    # Paginate
    per_page = 5
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    jobs_list = pagination.items
    
    # Get unique categories for filter
    categories = db.session.query(Job.category).distinct().all()
    categories = [c[0] for c in categories if c[0]]
    
    return render_template('jobs.html', 
                         jobs=jobs_list,
                         pagination=pagination,
                         search=search,
                         location=location,
                         job_type=job_type,
                         category=category,
                         categories=categories)


@app.route('/jobs/<int:job_id>')
def job_detail(job_id):
    """Job detail page."""
    job = Job.query.get_or_404(job_id)
    
    # Check if user has already applied
    has_applied = False
    if current_user.is_authenticated:
        application = Application.query.filter_by(
            user_id=current_user.id, 
            job_id=job_id
        ).first()
        has_applied = application is not None
    
    return render_template('job_detail.html', job=job, has_applied=has_applied)


@app.route('/jobs/<int:job_id>/apply', methods=['GET', 'POST'])
@login_required
def apply_job(job_id):
    """Apply for a job."""
    job = Job.query.get_or_404(job_id)
    
    # Check if user has already applied
    existing = Application.query.filter_by(
        user_id=current_user.id,
        job_id=job_id
    ).first()
    
    if existing:
        flash('You have already applied for this job.', 'warning')
        return redirect(url_for('job_detail', job_id=job_id))
    
    # Check if user is not an employer
    if current_user.role == 'employer':
        flash('Employers cannot apply for jobs.', 'danger')
        return redirect(url_for('job_detail', job_id=job_id))
    
    if request.method == 'POST':
        cover_letter = request.form.get('cover_letter', '')
        
        # Handle resume upload
        resume_filename = None
        resume = request.files.get('resume')
        if resume:
            # Create uploads directory if it doesn't exist
            upload_folder = os.path.join(app.root_path, 'static', 'uploads', 'resumes')
            os.makedirs(upload_folder, exist_ok=True)
            
            # Save the file with a unique name
            filename = f"{current_user.id}_{job_id}_{resume.filename}"
            filepath = os.path.join(upload_folder, filename)
            resume.save(filepath)
            resume_filename = f"uploads/resumes/{filename}"
        
        application = Application(
            user_id=current_user.id,
            job_id=job_id,
            cover_letter=cover_letter,
            resume=resume_filename
        )
        
        db.session.add(application)
        db.session.commit()
        
        flash('Your application has been submitted successfully!', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('application.html', job=job)


@app.route('/post-job', methods=['GET', 'POST'])
@login_required
def post_job():
    """Post a new job (employers only)."""
    if current_user.role not in ['employer', 'admin']:
        flash('Only employers can post jobs.', 'danger')
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        title = request.form.get('title')
        company = request.form.get('company')
        location = request.form.get('location')
        description = request.form.get('description')
        requirements = request.form.get('requirements')
        salary_min = request.form.get('salary_min', type=int)
        salary_max = request.form.get('salary_max', type=int)
        job_type = request.form.get('job_type')
        category = request.form.get('category')
        
        job = Job(
            title=title,
            company=company,
            location=location,
            description=description,
            requirements=requirements,
            salary_min=salary_min,
            salary_max=salary_max,
            job_type=job_type,
            category=category,
            user_id=current_user.id
        )
        
        db.session.add(job)
        db.session.commit()
        
        flash('Job posted successfully!', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('post_job.html')


@app.route('/jobs/<int:job_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_job(job_id):
    """Edit a job (owner only)."""
    job = Job.query.get_or_404(job_id)
    
    # Check ownership
    if job.user_id != current_user.id and current_user.role != 'admin':
        abort(403)
    
    if request.method == 'POST':
        job.title = request.form.get('title')
        job.company = request.form.get('company')
        job.location = request.form.get('location')
        job.description = request.form.get('description')
        job.requirements = request.form.get('requirements')
        job.salary_min = request.form.get('salary_min', type=int)
        job.salary_max = request.form.get('salary_max', type=int)
        job.job_type = request.form.get('job_type')
        job.category = request.form.get('category')
        
        db.session.commit()
        
        flash('Job updated successfully!', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('post_job.html', job=job)


@app.route('/jobs/<int:job_id>/delete', methods=['POST'])
@login_required
def delete_job(job_id):
    """Delete a job (owner only)."""
    job = Job.query.get_or_404(job_id)
    
    # Check ownership
    if job.user_id != current_user.id and current_user.role != 'admin':
        abort(403)
    
    db.session.delete(job)
    db.session.commit()
    
    flash('Job deleted successfully!', 'success')
    return redirect(url_for('dashboard'))


@app.route('/dashboard')
@login_required
def dashboard():
    """User dashboard based on role."""
    if current_user.role == 'employer':
        # Employer: show posted jobs and applications
        jobs = Job.query.filter_by(user_id=current_user.id).order_by(Job.created_at.desc()).all()
        
        # Get application counts for each job
        job_data = []
        for job in jobs:
            applications = Application.query.filter_by(job_id=job.id).all()
            job_data.append({
                'job': job,
                'applications': applications,
                'pending': sum(1 for a in applications if a.status == 'pending'),
                'accepted': sum(1 for a in applications if a.status == 'accepted'),
                'rejected': sum(1 for a in applications if a.status == 'rejected')
            })
        
        return render_template('dashboard.html', job_data=job_data)
    
    elif current_user.role == 'seeker':
        # Job seeker: show applied jobs
        applications = Application.query.filter_by(
            user_id=current_user.id
        ).order_by(Application.applied_at.desc()).all()
        
        return render_template('dashboard.html', applications=applications)
    
    else:
        # Admin: show all users and jobs
        users = User.query.all()
        jobs = Job.query.order_by(Job.created_at.desc()).all()
        applications = Application.query.order_by(Application.applied_at.desc()).all()
        
        return render_template('dashboard.html', 
                             users=users, 
                             jobs=jobs, 
                             applications=applications)


@app.route('/applications/<int:application_id>/status', methods=['POST'])
@login_required
def update_application_status(application_id):
    """Update application status (employers only)."""
    application = Application.query.get_or_404(application_id)
    job = Job.query.get(application.job_id)
    
    # Check if user owns the job
    if job.user_id != current_user.id and current_user.role != 'admin':
        abort(403)
    
    status = request.form.get('status')
    if status in ['pending', 'accepted', 'rejected']:
        application.status = status
        db.session.commit()
        flash(f'Application status updated to {status}.', 'success')
    
    return redirect(url_for('dashboard'))


# ==================== Authentication Routes ====================

@app.route('/register', methods=['GET', 'POST'])
def register():
    """User registration."""
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        role = request.form.get('role', 'seeker')
        
        # Validation
        if password != confirm_password:
            flash('Passwords do not match.', 'danger')
            return render_template('register.html')
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists.', 'danger')
            return render_template('register.html')
        
        if User.query.filter_by(email=email).first():
            flash('Email already exists.', 'danger')
            return render_template('register.html')
        
        # Create user
        user = User(username=username, email=email, role=role)
        user.set_password(password)
        
        db.session.add(user)
        db.session.commit()
        
        flash('Registration successful! Please log in.', 'success')
        return redirect(url_for('login'))
    
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    """User login."""
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        
        user = User.query.filter_by(email=email).first()
        
        if user and user.check_password(password):
            login_user(user)
            flash('Logged in successfully!', 'success')
            
            next_page = request.args.get('next')
            return redirect(next_page) if next_page else redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password.', 'danger')
    
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    """User logout."""
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


# ==================== API Routes ====================

@app.route('/api/dashboard-stats')
def api_dashboard_stats():
    """API endpoint to get real-time dashboard stats."""
    from flask import jsonify
    total_jobs = Job.query.count()
    total_applications = Application.query.count()
    pending_applications = Application.query.filter_by(status='pending').count()
    return jsonify({
        'total_jobs': total_jobs,
        'total_applications': total_applications,
        'pending_applications': pending_applications
    })


@app.route('/api/job-count')
def api_job_count():
    """API endpoint to get real-time job count."""
    from flask import jsonify
    count = Job.query.count()
    return jsonify({'count': count})


@app.route('/api/external-jobs')
def external_jobs():
    """Fetch external jobs from API (optional feature)."""
    # This is a placeholder for external API integration
    # In production, you would use the JSearch API or similar
    api_key = app.config.get('JSEARCH_API_KEY')
    
    if not api_key:
        return {'jobs': [], 'message': 'API key not configured'}
    
    search = request.args.get('search', 'python developer')
    page = request.args.get('page', 1)
    
    try:
        response = requests.get(
            'https://jsearch.p.rapidapi.com/search',
            params={'query': search, 'page': page, 'num_pages': 1},
            headers={
                'X-RapidAPI-Key': api_key,
                'X-RapidAPI-Host': 'jsearch.p.rapidapi.com'
            },
            timeout=10
        )
        
        if response.status_code == 200:
            data = response.json()
            return {'jobs': data.get('data', [])}
        else:
            return {'jobs': [], 'message': 'Failed to fetch jobs'}
    except Exception as e:
        return {'jobs': [], 'message': str(e)}


# ==================== Error Handlers ====================

@app.errorhandler(404)
def not_found_error(error):
    """404 error handler."""
    return render_template('error.html', error=error, code=404), 404


@app.errorhandler(500)
def internal_error(error):
    """500 error handler."""
    db.session.rollback()
    return render_template('error.html', error=error, code=500), 500


@app.errorhandler(403)
def forbidden_error(error):
    """403 error handler."""
    return render_template('error.html', error=error, code=403), 403


# ==================== CLI Commands ====================

@app.cli.command('init-db')
def init_db():
    """Initialize the database."""
    db.create_all()
    print('Database initialized successfully!')


@app.cli.command('create-admin')
def create_admin():
    """Create an admin user."""
    username = input('Username: ')
    email = input('Email: ')
    password = input('Password: ')
    
    admin = User(username=username, email=email, role='admin')
    admin.set_password(password)
    
    db.session.add(admin)
    db.session.commit()
    
    print(f'Admin user {username} created successfully!')


@app.cli.command('seed-jobs')
def seed_jobs():
    """Seed the database with sample jobs."""
    from datetime import datetime
    
    # Get or create an employer user
    employer = User.query.filter_by(role='employer').first()
    
    if not employer:
        # Create a default employer
        employer = User(
            username='techcorp',
            email='careers@techcorp.com',
            role='employer'
        )
        employer.set_password('password123')
        db.session.add(employer)
        db.session.commit()
        print(f'Created default employer: {employer.username}')
    
    # Sample jobs data - 15 diverse jobs
    jobs_data = [
        {
            'title': 'Senior Python Developer',
            'company': 'TechCorp Solutions',
            'location': 'Banglore, India',
            'description': 'We are looking for a Senior Python Developer to join our dynamic team. You will be responsible for building scalable web applications and microservices.',
            'requirements': '5+ years of Python experience, Django/Flask expertise, PostgreSQL, Docker, AWS experience required.',
            'salary_min': 120000,
            'salary_max': 160000,
            'job_type': 'full-time',
            'category': 'IT'
        },
        {
            'title': 'Frontend Developer',
            'company': 'WebFlow Studios',
            'location': 'Remote',
            'description': 'Join our creative team as a Frontend Developer. You will build beautiful, responsive web interfaces using modern JavaScript frameworks.',
            'requirements': '3+ years React/Vue experience, TypeScript, CSS3, responsive design skills.',
            'salary_min': 80000,
            'salary_max': 120000,
            'job_type': 'full-time',
            'category': 'IT'
        },
        {
            'title': 'Digital Marketing Manager',
            'company': 'GrowthHack Agency',
            'location': 'Noida, India',
            'description': 'Looking for a Digital Marketing Manager to lead our marketing campaigns and drive customer acquisition.',
            'requirements': '5+ years digital marketing experience, SEO, SEM, social media marketing expertise.',
            'salary_min': 90000,
            'salary_max': 130000,
            'job_type': 'full-time',
            'category': 'Marketing'
        },
        {
            'title': 'Sales Representative',
            'company': 'Enterprise Solutions Inc',
            'location': 'Banglore, India',
            'description': 'We need a results-driven Sales Representative to expand our client base and maintain relationships with key accounts.',
            'requirements': '2+ years B2B sales experience, excellent communication, CRM knowledge.',
            'salary_min': 50000,
            'salary_max': 80000,
            'job_type': 'full-time',
            'category': 'Sales'
        },
        {
            'title': 'HR Coordinator',
            'company': 'PeopleFirst HR',
            'location': 'Banglore, India',
            'description': 'Seeking an HR Coordinator to support our HR team with recruitment, onboarding, and employee relations.',
            'requirements': '1+ years HR experience, HRIS knowledge, strong interpersonal skills.',
            'salary_min': 45000,
            'salary_max': 60000,
            'job_type': 'full-time',
            'category': 'HR'
        },
        {
            'title': 'Financial Analyst',
            'company': 'Summit Finance Group',
            'location': 'Gurgaon, India',
            'description': 'Join our finance team as a Financial Analyst to analyze financial data and provide strategic recommendations.',
            'requirements': '3+ years financial analysis, Excel proficiency, CFA preferred.',
            'salary_min': 70000,
            'salary_max': 95000,
            'job_type': 'full-time',
            'category': 'Finance'
        },
        {
            'title': 'UI/UX Designer',
            'company': 'Creative Minds Studio',
            'location': 'Mumbai, India',
            'description': 'We are looking for a talented UI/UX Designer to create intuitive and visually appealing user interfaces.',
            'requirements': '3+ years UI/UX experience, Figma, Sketch, user research skills.',
            'salary_min': 85000,
            'salary_max': 115000,
            'job_type': 'full-time',
            'category': 'Design'
        },
        {
            'title': 'Data Scientist',
            'company': 'DataDriven AI',
            'location': 'Banglore, India',
            'description': 'Join our AI team to develop machine learning models and analyze complex datasets.',
            'requirements': 'Python, R, TensorFlow/PyTorch, statistical analysis, PhD preferred.',
            'salary_min': 130000,
            'salary_max': 180000,
            'job_type': 'full-time',
            'category': 'IT'
        },
        {
            'title': 'Content Writer',
            'company': 'ContentPro Media',
            'location': 'Remote',
            'description': 'Create engaging content for our blogs, social media, and marketing materials.',
            'requirements': 'Excellent writing skills, SEO knowledge, portfolio required.',
            'salary_min': 40000,
            'salary_max': 60000,
            'job_type': 'part-time',
            'category': 'Marketing'
        },
        {
            'title': 'DevOps Engineer',
            'company': 'CloudTech Systems',
            'location': 'Delhi, India',
            'description': 'Looking for a DevOps Engineer to manage our cloud infrastructure and CI/CD pipelines.',
            'requirements': 'AWS/Azure, Kubernetes, Docker, Jenkins, Terraform experience.',
            'salary_min': 110000,
            'salary_max': 150000,
            'job_type': 'full-time',
            'category': 'IT'
        },
        {
            'title': 'Marketing Intern',
            'company': 'StartupHub',
            'location': 'Chennai, India',
            'description': 'Summer internship opportunity to learn digital marketing fundamentals.',
            'requirements': 'Currently pursuing marketing degree, eager to learn, social media savvy.',
            'salary_min': 30000,
            'salary_max': 35000,
            'job_type': 'internship',
            'category': 'Marketing'
        },
        {
            'title': 'Project Manager',
            'company': 'BuildRight Construction',
            'location': 'Hyderabad, India',
            'description': 'Lead construction projects from planning to completion. Manage teams and budgets.',
            'requirements': '5+ years project management, PMP certified, construction experience.',
            'salary_min': 95000,
            'salary_max': 130000,
            'job_type': 'full-time',
            'category': 'Management'
        },
        {
            'title': 'Graphic Designer',
            'company': 'BrandVision Agency',
            'location': 'Ahmedabad, India',
            'description': 'Create visual designs for clients including logos, brochures, and social media graphics.',
            'requirements': 'Adobe Creative Suite, portfolio, 2+ years experience.',
            'salary_min': 50000,
            'salary_max': 75000,
            'job_type': 'contract',
            'category': 'Design'
        },
        {
            'title': 'Customer Support Specialist',
            'company': 'HelpDesk Plus',
            'location': 'Remote',
            'description': 'Provide excellent customer support via email, chat, and phone.',
            'requirements': '1+ years customer service, communication skills, tech-savvy.',
            'salary_min': 35000,
            'salary_max': 50000,
            'job_type': 'full-time',
            'category': 'Customer Service'
        },
        {
            'title': 'Mobile App Developer',
            'company': 'AppWorks Mobile',
            'location': 'Lucknow, India',
            'description': 'Develop cross-platform mobile applications for iOS and Android.',
            'requirements': 'React Native/Flutter, 3+ years mobile development, publishing experience.',
            'salary_min': 100000,
            'salary_max': 140000,
            'job_type': 'full-time',
            'category': 'IT'
        }
    ]
    
    # Add jobs to database
    jobs_added = 0
    for job_data in jobs_data:
        # Check if job already exists
        existing_job = Job.query.filter_by(
            title=job_data['title'],
            company=job_data['company']
        ).first()
        
        if not existing_job:
            job = Job(
                title=job_data['title'],
                company=job_data['company'],
                location=job_data['location'],
                description=job_data['description'],
                requirements=job_data['requirements'],
                salary_min=job_data['salary_min'],
                salary_max=job_data['salary_max'],
                job_type=job_data['job_type'],
                category=job_data['category'],
                user_id=employer.id
            )
            db.session.add(job)
            jobs_added += 1
    
    db.session.commit()
    print(f'Successfully added {jobs_added} jobs to the database!')


# ==================== Main ====================

if __name__ == '__main__':
    # Create database if it doesn't exist
    with app.app_context():
        db.create_all()
    
    app.run(debug=True, host='0.0.0.0', port=5000)
