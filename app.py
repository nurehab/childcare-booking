"""نظام حجز رعاية الأطفال المنزلية — Home Childcare Booking System.

Parents search approved babysitters by area, date, price, rating and experience, read their profile and
reviews, then book a home visit for one or more of their children and follow the booking until the service
ends (pending → confirmed → completed, or cancelled). Sitters receive booking requests, accept or decline them,
mark them completed and write a short report for the parents. The admin reviews sitters' data and approves them
before they appear, manages users and bookings and sees the reports.
The whole backend is in this file: settings, database, helpers and routes.

    python app.py      # creates database.db on the first run and starts the site

The admin account is created automatically:  admin@gmail.com / 12345
"""
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, g
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date, timedelta
from functools import wraps
from urllib.parse import urlencode
import sqlite3
import secrets
import uuid
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, 'static', 'uploads')

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'childcare-change-this-secret-key')
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024      # sitter photos up to 5 MB
DATABASE = os.environ.get('DATABASE_PATH', os.path.join(BASE_DIR, 'database.db'))

SITE = {'name': 'نظام حجز رعاية الأطفال المنزلية', 'short_name': 'حضن', 'tagline': 'جليسة موثوقة لطفلك في بيتك'}

ADMIN_EMAIL = 'admin@gmail.com'
ADMIN_PASSWORD = '12345'
PASSWORD_MIN = 6
IMAGE_TYPES = {'png', 'jpg', 'jpeg', 'webp', 'gif'}
MAX_HOURS = 12
MAX_CHILDREN = 4
EXTRA_CHILD_RATE = 20          # EGP per hour for every child after the first
FIRST_BOOKING_DISCOUNT = 10    # % off the parent's first booking (marketing strategy: «خصم على الحجز الأول»)
COMMISSION = 10                # % the platform takes from each completed booking (business model)
FREE_COMMISSION_DAYS = 60      # new sitters pay no commission for their first 60 days (marketing strategy)
CANCEL_HOURS = 3               # a parent can cancel up to 3 hours before the visit

STATUSES = {'pending': 'قيد الانتظار', 'confirmed': 'مؤكد', 'completed': 'مكتمل', 'cancelled': 'ملغي'}
STATUS_FLOW = ['pending', 'confirmed', 'completed']
SITTER_STATUSES = {'pending': 'تحت المراجعة', 'approved': 'معتمدة', 'rejected': 'محتاجة استكمال', 'suspended': 'موقوفة'}
AREAS = ['مدينة نصر', 'مصر الجديدة', 'المعادي', 'الزمالك', 'الدقي', 'المهندسين', 'التجمع الخامس', 'الشروق',
         'الشيخ زايد', '6 أكتوبر', 'الهرم', 'الإسكندرية']
WEEKDAYS = ['الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد']   # Python's weekday() order
DAY_ORDER = [5, 6, 0, 1, 2, 3, 4]                                                       # Saturday first, as in Egypt
SKILLS = {'babies': ('رضّع (أقل من سنة)', 'fa-baby'), 'firstaid': ('إسعافات أولية', 'fa-first-aid'),
          'homework': ('مساعدة في المذاكرة', 'fa-book-open'), 'special': ('ذوي الاحتياجات الخاصة', 'fa-hands-helping'),
          'languages': ('لغات (إنجليزي/فرنساوي)', 'fa-language'), 'cooking': ('أكل صحي للأطفال', 'fa-carrot'),
          'night': ('سهر وبيات', 'fa-moon'), 'twins': ('توائم وأطفال كتير', 'fa-users')}
SORTS = {'rating': 'الأعلى تقييمًا', 'price': 'الأرخص', 'years': 'الأكثر خبرة', 'new': 'الأحدث'}
# The sitter's short report after the visit: what the child did.
REPORT_ITEMS = {'ate': ('أكل كويس', 'fa-utensils'), 'slept': ('نام', 'fa-bed'), 'played': ('لعب واتبسط', 'fa-puzzle-piece'),
                'studied': ('ذاكر', 'fa-pencil-alt'), 'calm': ('كان هادي', 'fa-smile'), 'bath': ('استحمى', 'fa-bath')}
ARABIC_MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو',
                 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']
# Content marketing: «نصائح حول رعاية الأطفال وكيفية اختيار الجليسة المناسبة».
TIPS = [
    ('fa-user-check', 'اقرا الملف كويس', 'سنين الخبرة والمهارات والتقييمات بتقولك كتير. الجليسات هنا كلهم اتراجعت بياناتهم قبل ما يظهروا.'),
    ('fa-notes-medical', 'اكتب ملاحظات طفلك', 'الحساسية والأدوية والأكل اللي بيحبه ومواعيد النوم. الجليسة بتشوفها أول ما الحجز يتأكد.'),
    ('fa-phone-alt', 'رقم للطوارئ', 'سيب رقم قريب أو جار في بياناتك، بيظهر للجليسة مع الحجز المؤكد.'),
    ('fa-door-open', 'أول زيارة وإنت موجود', 'خلّي أول مرة ساعة وإنت في البيت عشان طفلك يتعود عليها.'),
    ('fa-list-ul', 'قواعد البيت', 'الشاشات، الحلويات، الأماكن الممنوعة… اكتبها في ملاحظات الحجز.'),
    ('fa-star', 'قيّم بعد كل زيارة', 'تقييمك بيساعد الأسر التانية ويحفّز الجليسات على خدمة أحسن.'),
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = '''
-- «ولي الأمر» (name, phone, address, password), «جليسة الأطفال» and «المسؤول» in one table with a role.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'parent',        -- parent / sitter / admin
    area TEXT,                                   -- «المنطقة»
    address TEXT,                                -- parent: «العنوان»
    emergency_phone TEXT,                        -- parent: a relative or neighbour, shown to the sitter of a confirmed booking
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- The sitter's profile: «المنطقة، سنوات الخبرة، سعر الساعة» + availability, skills and the admin's review.
CREATE TABLE IF NOT EXISTS sitters (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    bio TEXT,
    years INTEGER NOT NULL DEFAULT 0,
    hourly_rate INTEGER NOT NULL DEFAULT 0,
    age INTEGER,
    national_id TEXT,                            -- checked by the admin, never shown to parents
    education TEXT,
    skills TEXT NOT NULL DEFAULT '',             -- comma separated SKILLS keys
    days TEXT NOT NULL DEFAULT '',               -- comma separated weekday numbers (0 Monday … 6 Sunday)
    from_time TEXT NOT NULL DEFAULT '08:00',
    to_time TEXT NOT NULL DEFAULT '20:00',
    max_children INTEGER NOT NULL DEFAULT 2,
    photo TEXT,
    status TEXT NOT NULL DEFAULT 'pending',      -- pending / approved / rejected / suspended
    review_note TEXT,
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,     -- «يعتمد»
    approved_at TEXT
);

-- «الطفل»: name, birth date and special notes. «يملك»: a parent has many children.
CREATE TABLE IF NOT EXISTS children (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    birth_date TEXT NOT NULL,
    gender TEXT NOT NULL DEFAULT 'boy',          -- boy / girl
    notes TEXT,                                  -- allergies, medicines, food, sleep… shown to the sitter once confirmed
    created_at TEXT NOT NULL
);

-- «الحجز»: date, start time, hours, cost, status and rating. «يقوم بـ» (parent) and «تنفّذ» (sitter).
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sitter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL,                           -- YYYY-MM-DD
    start_time TEXT NOT NULL,                    -- HH:MM
    hours INTEGER NOT NULL,
    rate INTEGER NOT NULL,                       -- the sitter's hourly rate when booked
    cost INTEGER NOT NULL,
    discount INTEGER NOT NULL DEFAULT 0,
    address TEXT NOT NULL,
    notes TEXT,
    status TEXT NOT NULL DEFAULT 'pending',      -- pending / confirmed / completed / cancelled
    cancel_reason TEXT,
    cancelled_by TEXT,                           -- parent / sitter / admin
    report TEXT,                                 -- comma separated REPORT_ITEMS keys
    report_note TEXT,
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    review TEXT,
    rated_at TEXT,
    reminded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- «يشمل»: a booking covers one or more children (M:N).
CREATE TABLE IF NOT EXISTS booking_children (
    booking_id INTEGER NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    PRIMARY KEY (booking_id, child_id)
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    link TEXT,
    icon TEXT NOT NULL DEFAULT 'fa-bell',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
'''

# name, email, phone, area, bio, years, rate, age, national id, education, skills, days, from, to, max children, status, days since approval
SAMPLE_SITTERS = [
    ('منى عبد الله', 'mona@sitter.com', '01011112222', 'مدينة نصر', 'أم لطفلين وخريجة تربية رياض أطفال. بحب الحواديت والأنشطة اليدوية، وعندي شهادة إسعافات أولية من الهلال الأحمر.',
     8, 90, 34, '29012011234567', 'بكالوريوس رياض أطفال', 'babies,firstaid,homework', '5,6,0,1,2,3', '08:00', '22:00', 3, 'approved', 300),
    ('سلمى يوسف', 'salma@sitter.com', '01111112222', 'المعادي', 'طالبة طب في سنة الامتياز، بحب الأطفال جدًا وبساعد في المذاكرة والإنجليزي.',
     3, 70, 24, '30101011234567', 'كلية الطب', 'homework,languages,firstaid', '4,5,6', '14:00', '23:00', 2, 'approved', 120),
    ('أم ياسين (نادية)', 'nadia@sitter.com', '01211112222', 'التجمع الخامس', 'خبرة 15 سنة في رعاية الرضّع والتوائم، اشتغلت مع أسر كتير بتوصيات.',
     15, 120, 46, '27805051234567', 'دبلوم تمريض', 'babies,twins,night,cooking', '0,1,2,3,4,5,6', '07:00', '23:59', 4, 'approved', 500),
    ('رحاب سمير', 'rehab@sitter.com', '01511112222', 'الشيخ زايد', 'أخصائية تخاطب ومتدربة على التعامل مع أطفال التوحد وفرط الحركة.',
     6, 110, 31, '29303031234567', 'ماجستير تخاطب', 'special,homework,firstaid', '6,0,1,2,3', '09:00', '18:00', 2, 'approved', 20),
    ('هدى كمال', 'hoda@sitter.com', '01022223333', 'الدقي', 'جليسة جديدة، خريجة آداب وبحب الرسم والأشغال مع الأطفال.',
     1, 60, 23, '30202021234567', 'كلية الآداب', 'homework', '5,6,0', '10:00', '20:00', 2, 'pending', None),
    ('دعاء ماهر', 'doaa@sitter.com', '01122223333', 'الهرم', 'عايزة أشتغل جليسة.',
     0, 0, None, '', '', '', '', '08:00', '20:00', 1, 'pending', None),
]
# name, email, phone, area, address, emergency phone, [(child name, years old, gender, notes)]
SAMPLE_PARENTS = [
    ('ريم أحمد', 'reem@parent.com', '01033334444', 'مدينة نصر', 'الحي العاشر، شارع مصطفى النحاس، عمارة 12 شقة 8', '01099990000',
     [('ليلى', 4, 'girl', 'عندها حساسية من الفول السوداني. بتنام الساعة 8.'), ('آدم', 1, 'boy', 'بيرضع صناعي كل 3 ساعات، الببرونة في المطبخ.')]),
    ('محمد طارق', 'mohamed@parent.com', '01133334444', 'المعادي', 'شارع 9، فيلا 4', '01188880000',
     [('يوسف', 8, 'boy', 'محتاج مساعدة في واجب الرياضيات.')]),
    ('دينا فاروق', 'dina@parent.com', '01233334444', 'التجمع الخامس', 'كمبوند الياسمين، فيلا 21', '',
     [('مريم', 2, 'girl', ''), ('سليم', 2, 'boy', 'توأم مريم، بيحب الكرتون.')]),
]
# parent index, sitter index, child indexes, day offset, start, hours, status, rating, review, report
SAMPLE_BOOKINGS = [
    (0, 0, [0, 1], -10, '17:00', 4, 'completed', 5, 'منى ممتازة! ليلى حبتها جدًا والبيت كان نضيف ومرتب لما رجعنا.', 'ate,slept,played'),
    (1, 1, [0], -6, '16:00', 3, 'completed', 5, 'ساعدت يوسف في الواجب وكانت في الميعاد بالظبط.', 'studied,ate,calm'),
    (2, 2, [0, 1], -4, '19:00', 5, 'completed', 4, 'خبرة كبيرة مع التوائم، بس اتأخرت ربع ساعة.', 'ate,slept,bath'),
    (0, 0, [0], 2, '18:00', 3, 'confirmed', None, None, None),
    (1, 1, [0], 3, '17:00', 2, 'pending', None, None, None),
    (2, 2, [0, 1], 1, '20:00', 4, 'pending', None, None, None),
    (0, 3, [0], 5, '10:00', 2, 'cancelled', None, None, None),
]


def get_db():
    """One connection per request, closed at the end of the request."""
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    rows = get_db().execute(sql, args).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    db = get_db()
    cursor = db.execute(sql, args)
    db.commit()
    return cursor


def count(sql, args=()):
    return get_db().execute(sql, args).fetchone()[0]


def now_text():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def today_text():
    return date.today().isoformat()


def init_db():
    """Create the tables and the admin account. On the very first run also add sample content."""
    first_run = not os.path.exists(DATABASE)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    db = sqlite3.connect(DATABASE)
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript(SCHEMA)
    if not db.execute('SELECT 1 FROM users WHERE email = ?', (ADMIN_EMAIL,)).fetchone():
        db.execute("INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
                   ('إدارة النظام', ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), now_text()))
    if first_run:
        seed_samples(db)
    db.commit()
    db.close()


def seed_samples(db):
    """Sample sitters, parents and children (password 12345) and bookings in every status."""
    stamp = now_text()
    password = generate_password_hash('12345')
    admin_id = db.execute('SELECT id FROM users WHERE email = ?', (ADMIN_EMAIL,)).fetchone()[0]
    sitters = []
    for (name, email, phone, area, bio, years, rate, age, nid, edu, skills, days, frm, to, maxc, status, approved_days) in SAMPLE_SITTERS:
        joined = (datetime.now() - timedelta(days=(approved_days or 0) + 3)).strftime('%Y-%m-%d %H:%M:%S')
        user_id = db.execute("INSERT INTO users (name, email, phone, password_hash, role, area, created_at) VALUES (?, ?, ?, ?, 'sitter', ?, ?)",
                             (name, email, phone, password, area, joined)).lastrowid
        approved_at = (datetime.now() - timedelta(days=approved_days)).strftime('%Y-%m-%d %H:%M:%S') if approved_days is not None else None
        db.execute('''INSERT INTO sitters (user_id, bio, years, hourly_rate, age, national_id, education, skills, days, from_time, to_time,
                      max_children, status, approved_by, approved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                   (user_id, bio, years, rate, age, nid, edu, skills, days, frm, to, maxc, status,
                    admin_id if approved_at else None, approved_at))
        sitters.append((user_id, rate))
    parents = []
    for name, email, phone, area, address, emergency, kids in SAMPLE_PARENTS:
        user_id = db.execute('''INSERT INTO users (name, email, phone, password_hash, area, address, emergency_phone, created_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', (name, email, phone, password, area, address, emergency, stamp)).lastrowid
        ids = []
        for kid, years_old, gender, notes in kids:
            birth = date.today().replace(year=date.today().year - years_old) - timedelta(days=40)
            ids.append(db.execute('INSERT INTO children (parent_id, name, birth_date, gender, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                                  (user_id, kid, birth.isoformat(), gender, notes or None, stamp)).lastrowid)
        parents.append((user_id, address, ids))
    for pi, si, kids, offset, start, hours, status, rating, review, report in SAMPLE_BOOKINGS:
        parent_id, address, child_ids = parents[pi]
        sitter_id, rate = sitters[si]
        chosen = [child_ids[k] for k in kids]
        cost = booking_cost(rate, hours, len(chosen))
        booking_id = db.execute('''INSERT INTO bookings (parent_id, sitter_id, day, start_time, hours, rate, cost, address, status, cancel_reason,
                                   cancelled_by, report, rating, review, rated_at, created_at, updated_at)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                (parent_id, sitter_id, (date.today() + timedelta(days=offset)).isoformat(), start, hours, rate, cost, address,
                                 status, 'الجليسة مش متاحة اليوم ده' if status == 'cancelled' else None, 'sitter' if status == 'cancelled' else None,
                                 report, rating, review, stamp if rating else None, stamp, stamp)).lastrowid
        for child_id in chosen:
            db.execute('INSERT INTO booking_children (booking_id, child_id) VALUES (?, ?)', (booking_id, child_id))


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def form_values(*keys):
    return {key: request.form.get(key, '').strip() for key in keys}


def flash_errors(errors):
    for message in errors:
        flash(message, 'error')


def save_image(file):
    """Save an uploaded photo in static/uploads. Returns (filename, error)."""
    if not file or not file.filename:
        return None, None
    extension = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if extension not in IMAGE_TYPES:
        return None, 'الصورة لازم تكون PNG أو JPG أو WEBP أو GIF.'
    filename = f'{uuid.uuid4().hex}.{extension}'
    file.save(os.path.join(UPLOAD_DIR, filename))
    return filename, None


def delete_image(filename):
    if filename:
        path = os.path.join(UPLOAD_DIR, os.path.basename(filename))
        if os.path.isfile(path):
            os.remove(path)


def parse_day(text):
    try:
        return datetime.strptime((text or '')[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def valid_clock(text):
    return bool(re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', text or ''))


def valid_phone(text):
    return bool(re.fullmatch(r'01[0125]\d{8}', text or ''))


def minutes(clock):
    hours, mins = clock.split(':')
    return int(hours) * 60 + int(mins)


def booking_cost(rate, hours, children):
    """«يحسب تكلفة الحجز تلقائيًا حسب عدد الساعات»: rate × hours, plus a small fee per hour for each extra child."""
    return rate * hours + EXTRA_CHILD_RATE * hours * max(children - 1, 0)


def starts_at(booking):
    return datetime.strptime(f'{booking["day"]} {booking["start_time"]}', '%Y-%m-%d %H:%M')


def age_text(birth):
    day = parse_day(birth)
    if not day:
        return ''
    months = (date.today().year - day.year) * 12 + date.today().month - day.month - (date.today().day < day.day)
    if months < 1:
        return 'حديث الولادة'
    if months < 12:
        return f'{months} شهور' if months > 2 else ('شهر' if months == 1 else 'شهرين')
    years = months // 12
    return 'سنة' if years == 1 else 'سنتين' if years == 2 else f'{years} سنين' if years <= 10 else f'{years} سنة'


def notify(user_id, text, link=None, icon='fa-bell'):
    if user_id:
        execute('INSERT INTO notifications (user_id, text, link, icon, created_at) VALUES (?, ?, ?, ?, ?)',
                (user_id, text, link, icon, now_text()))


def notify_admins(text, link, icon='fa-user-check'):
    for admin in query("SELECT id FROM users WHERE role = 'admin'"):
        notify(admin['id'], text, link, icon)


def booking_code(booking_id):
    return f'HC-{booking_id:05d}'


def safe_back(default):
    back = request.form.get('back', '')
    return back if back.startswith('/') and not back.startswith('//') else default


def missing_fields(sitter):
    """What the admin checks before approving («البيانات مكتملة؟»). Returns the list of missing items."""
    missing = []
    if not valid_phone(sitter['phone'] or ''):
        missing.append('رقم موبايل صحيح')
    if not sitter['area']:
        missing.append('المنطقة')
    if len(sitter['bio'] or '') < 30:
        missing.append('نبذة 30 حرف على الأقل')
    if not sitter['hourly_rate']:
        missing.append('سعر الساعة')
    if not re.fullmatch(r'\d{14}', sitter['national_id'] or ''):
        missing.append('الرقم القومي (14 رقم)')
    if not sitter['age'] or not 18 <= sitter['age'] <= 70:
        missing.append('السن (18 سنة أو أكتر)')
    if not sitter['days']:
        missing.append('أيام الشغل')
    return missing


def is_available(sitter, day, start, hours, ignore_booking=0):
    """Is the sitter free on that day and time? Checks her working days and hours and her other open bookings."""
    if str(day.weekday()) not in (sitter['days'] or '').split(','):
        return False, f'الجليسة مش بتشتغل يوم {WEEKDAYS[day.weekday()]}.'
    begin, end = minutes(start), minutes(start) + hours * 60
    to_time = 24 * 60 if sitter['to_time'] == '23:59' else minutes(sitter['to_time'])
    if begin < minutes(sitter['from_time']) or end > to_time:
        return False, f'مواعيد الجليسة من {nice_clock(sitter["from_time"])} لـ {nice_clock(sitter["to_time"])}.'
    for other in query('''SELECT start_time, hours FROM bookings WHERE sitter_id = ? AND day = ? AND id != ?
                          AND status IN ('pending', 'confirmed')''', (sitter['user_id'], day.isoformat(), ignore_booking)):
        o_begin = minutes(other['start_time'])
        if begin < o_begin + other['hours'] * 60 and o_begin < end:
            return False, 'الجليسة عندها حجز تاني في الوقت ده. جرّب ميعاد تاني.'
    return True, ''


def commission_rate(sitter):
    """New sitters pay no commission for their first FREE_COMMISSION_DAYS days after approval."""
    approved = sitter['approved_at']
    if approved and (datetime.now() - datetime.strptime(approved[:19], '%Y-%m-%d %H:%M:%S')).days < FREE_COMMISSION_DAYS:
        return 0
    return COMMISSION


# ---------------------------------------------------------------------------
# Login, roles and CSRF
# ---------------------------------------------------------------------------

def current_user():
    if 'user' not in g:
        user_id = session.get('user_id')
        g.user = query('SELECT * FROM users WHERE id = ?', (user_id,), one=True) if user_id else None
        if g.user is not None and not g.user['is_active']:
            session.clear()
            g.user = None
    return g.user


def my_sitter():
    me = current_user()
    return query(SITTERS_SQL + ' WHERE s.user_id = ?', (me['id'],), one=True) if me and me['role'] == 'sitter' else None


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            me = current_user()
            if me is None:
                flash('سجّل دخولك الأول عشان تكمّل.', 'error')
                return redirect(url_for('login', next=request.path))
            if roles and me['role'] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


login_required = role_required()
parent_required = role_required('parent')
sitter_required = role_required('sitter')
admin_required = role_required('admin')


def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(16)
    return session['csrf_token']


app.jinja_env.globals['csrf_token'] = csrf_token
app.jinja_env.globals['clean'] = lambda values, **changes: {k: v for k, v in {**values, **changes}.items() if v}


@app.before_request
def before_each_request():
    if request.method == 'POST':
        token = session.get('csrf_token')
        if not token or request.form.get('csrf_token') != token:
            abort(400)
    me = current_user()
    if me is not None and me['role'] in ('parent', 'sitter') and request.endpoint != 'static':
        send_reminders(me)


def send_reminders(me):
    """A reminder the day before (or the same day) for confirmed bookings, to both the parent and the sitter."""
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    column = 'parent_id' if me['role'] == 'parent' else 'sitter_id'
    flag = 1 if me['role'] == 'parent' else 2                      # reminded is a bit mask: 1 parent, 2 sitter
    for row in query(f'''SELECT b.id, b.day, b.start_time, p.name AS parent_name, s.name AS sitter_name FROM bookings b
                         JOIN users p ON p.id = b.parent_id JOIN users s ON s.id = b.sitter_id
                         WHERE b.{column} = ? AND b.status = 'confirmed' AND (b.reminded & ?) = 0 AND b.day BETWEEN ? AND ?''',
                     (me['id'], flag, today_text(), tomorrow)):
        who = row['sitter_name'] if me['role'] == 'parent' else f'أسرة {row["parent_name"]}'
        notify(me['id'], f'فكّرك: زيارة {who} {nice_date(row["day"])} الساعة {nice_clock(row["start_time"])}.',
               url_for('booking', booking_id=row['id']), 'fa-clock')
        execute('UPDATE bookings SET reminded = reminded | ? WHERE id = ?', (flag, row['id']))


# ---------------------------------------------------------------------------
# Template filters and values
# ---------------------------------------------------------------------------

ARABIC_DAYS = WEEKDAYS


@app.template_filter('nice_date')
def nice_date(value):
    day = parse_day(value)
    return f'{ARABIC_DAYS[day.weekday()]} {day.day} {ARABIC_MONTHS[day.month - 1]}' if day else ''


@app.template_filter('full_date')
def full_date(value):
    day = parse_day(value)
    return f'{day.day} {ARABIC_MONTHS[day.month - 1]} {day.year}' if day else ''


@app.template_filter('month_name')
def month_name(value):
    day = parse_day(value)
    return ARABIC_MONTHS[day.month - 1] if day else ''


@app.template_filter('nice_clock')
def nice_clock(value):
    try:
        moment = datetime.strptime(value or '', '%H:%M')
    except ValueError:
        return value or ''
    if moment.hour == 23 and moment.minute == 59:
        return '12 بالليل'
    return f'{(moment.hour - 1) % 12 + 1}:{moment.minute:02d} {"ص" if moment.hour < 12 else "م"}'


@app.template_filter('end_clock')
def end_clock(booking):
    end = minutes(booking['start_time']) + booking['hours'] * 60
    return nice_clock(f'{(end // 60) % 24:02d}:{end % 60:02d}') if end < 24 * 60 else '12 بالليل'


@app.template_filter('time_ago')
def time_ago(value):
    try:
        moment = datetime.strptime((value or '')[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return ''
    seconds = (datetime.now() - moment).total_seconds()
    if seconds < 60:
        return 'دلوقتي'
    if seconds < 3600:
        return f'من {int(seconds // 60)} دقيقة'
    if seconds < 86400:
        return f'من {int(seconds // 3600)} ساعة'
    return full_date(value)


@app.template_filter('initials')
def initials(name):
    words = [w for w in re.sub(r'[()]', '', name or '').split() if w]
    return ''.join(word[0] for word in words[:2]) or '؟'


@app.template_filter('first_name')
def first_name(name):
    words = (name or '').split()
    return words[0] if words else ''


@app.template_filter('age')
def age_filter(birth):
    return age_text(birth)


@app.template_filter('years')
def years_filter(value):
    n = int(value or 0)
    return 'أقل من سنة' if n == 0 else 'سنة' if n == 1 else 'سنتين' if n == 2 else f'{n} سنين' if n <= 10 else f'{n} سنة'


@app.template_filter('hours')
def hours_filter(value):
    n = int(value or 0)
    return 'ساعة' if n == 1 else 'ساعتين' if n == 2 else f'{n} ساعات' if n <= 10 else f'{n} ساعة'


@app.template_filter('csv')
def csv_filter(text):
    return [item for item in (text or '').split(',') if item]


@app.template_filter('money')
def money(value):
    return f'{int(value or 0):,} ج.م'.replace(',', '٬')


@app.template_filter('code')
def code_filter(booking_id):
    return booking_code(booking_id)


@app.context_processor
def template_values():
    me = current_user()
    unread = count('SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0', (me['id'],)) if me else 0
    badges = {}
    if me and me['role'] == 'admin':
        badges = {'sitters': count("SELECT COUNT(*) FROM sitters WHERE status = 'pending'")}
    elif me and me['role'] == 'sitter':
        badges = {'new': count("SELECT COUNT(*) FROM bookings WHERE sitter_id = ? AND status = 'pending'", (me['id'],))}
    elif me and me['role'] == 'parent':
        badges = {'rate': count("SELECT COUNT(*) FROM bookings WHERE parent_id = ? AND status = 'completed' AND rating IS NULL", (me['id'],))}
    return {'current_user': me, 'SITE': SITE, 'STATUSES': STATUSES, 'STATUS_FLOW': STATUS_FLOW, 'SITTER_STATUSES': SITTER_STATUSES,
            'AREAS': AREAS, 'WEEKDAYS': WEEKDAYS, 'DAY_ORDER': DAY_ORDER, 'SKILLS': SKILLS, 'SORTS': SORTS, 'REPORT_ITEMS': REPORT_ITEMS,
            'unread': unread, 'badges': badges, 'today': today_text(), 'year_now': date.today().year, 'MAX_HOURS': MAX_HOURS,
            'MAX_CHILDREN': MAX_CHILDREN, 'EXTRA_CHILD_RATE': EXTRA_CHILD_RATE, 'DISCOUNT': FIRST_BOOKING_DISCOUNT,
            'COMMISSION': COMMISSION, 'FREE_COMMISSION_DAYS': FREE_COMMISSION_DAYS, 'CANCEL_HOURS': CANCEL_HOURS}


# Sitters with their account data, rating and number of completed visits.
SITTERS_SQL = '''SELECT s.*, u.name, u.email, u.phone, u.area, u.is_active, u.created_at,
                        (SELECT ROUND(AVG(b.rating), 1) FROM bookings b WHERE b.sitter_id = s.user_id AND b.rating IS NOT NULL) AS rating,
                        (SELECT COUNT(b.rating) FROM bookings b WHERE b.sitter_id = s.user_id) AS ratings_count,
                        (SELECT COUNT(*) FROM bookings b WHERE b.sitter_id = s.user_id AND b.status = 'completed') AS visits
                 FROM sitters s JOIN users u ON u.id = s.user_id'''
PUBLIC = " WHERE s.status = 'approved' AND u.is_active = 1"
BOOKINGS_SQL = '''SELECT b.*, p.name AS parent_name, p.phone AS parent_phone, p.emergency_phone, p.area AS parent_area,
                         s.name AS sitter_name, s.phone AS sitter_phone, st.photo AS sitter_photo
                  FROM bookings b JOIN users p ON p.id = b.parent_id JOIN users s ON s.id = b.sitter_id
                  JOIN sitters st ON st.user_id = b.sitter_id'''


def booking_children(booking_ids):
    """{booking id: [children]} for a list of bookings, in one query."""
    result = {bid: [] for bid in booking_ids}
    if booking_ids:
        marks = ','.join('?' * len(booking_ids))
        for row in query(f'''SELECT bc.booking_id, c.* FROM booking_children bc JOIN children c ON c.id = bc.child_id
                             WHERE bc.booking_id IN ({marks}) ORDER BY c.birth_date DESC''', booking_ids):
            result[row['booking_id']].append(row)
    return result


def is_first_booking(parent_id):
    return not query("SELECT 1 FROM bookings WHERE parent_id = ? AND status != 'cancelled'", (parent_id,), one=True)


# ---------------------------------------------------------------------------
# Public pages: home, search sitters, sitter profile + booking, how it works
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    top = query(SITTERS_SQL + PUBLIC + ' ORDER BY rating IS NULL, rating DESC, visits DESC LIMIT 4')
    reviews = query('''SELECT b.rating, b.review, p.name AS parent_name, s.name AS sitter_name FROM bookings b
                       JOIN users p ON p.id = b.parent_id JOIN users s ON s.id = b.sitter_id
                       WHERE b.review IS NOT NULL ORDER BY b.rated_at DESC LIMIT 3''')
    stats = {'sitters': count(f'SELECT COUNT(*) FROM sitters s JOIN users u ON u.id = s.user_id {PUBLIC}'),
             'families': count("SELECT COUNT(*) FROM users WHERE role = 'parent'"),
             'visits': count("SELECT COUNT(*) FROM bookings WHERE status = 'completed'"),
             'rating': query('SELECT ROUND(AVG(rating), 1) AS a FROM bookings', one=True)['a'] or 0,
             'areas': count(f'SELECT COUNT(DISTINCT u.area) FROM sitters s JOIN users u ON u.id = s.user_id {PUBLIC}')}
    return render_template('index/index.html', top=top, reviews=reviews, stats=stats, tips=TIPS[:3])


@app.route('/sitters')
def sitters():
    """«البحث عن جليسة» + «التصفية حسب المنطقة والسعر» (and date, time, rating, experience and skills)."""
    f = {key: request.args.get(key, '').strip() for key in ('q', 'area', 'day', 'start', 'hours', 'max_rate', 'min_years', 'skill', 'sort')}
    sql, args = SITTERS_SQL + PUBLIC, []
    if f['area'] in AREAS:
        sql += ' AND u.area = ?'
        args.append(f['area'])
    if f['max_rate'].isdigit():
        sql += ' AND s.hourly_rate <= ?'
        args.append(int(f['max_rate']))
    if f['min_years'].isdigit():
        sql += ' AND s.years >= ?'
        args.append(int(f['min_years']))
    if f['skill'] in SKILLS:
        sql += " AND (',' || s.skills || ',') LIKE ?"
        args.append(f'%,{f["skill"]},%')
    if f['q']:
        sql += ' AND (u.name LIKE ? OR s.bio LIKE ?)'
        args += [f'%{f["q"]}%'] * 2
    order = {'price': 's.hourly_rate', 'years': 's.years DESC', 'new': 's.approved_at DESC'}.get(f['sort'], 'rating IS NULL, rating DESC, visits DESC')
    rows = query(f'{sql} ORDER BY {order}', args)
    day = parse_day(f['day'])
    if day and day >= date.today():                     # «عرض الجليسات المتاحة» on that day (and time, if given)
        hours = int(f['hours']) if f['hours'].isdigit() and 1 <= int(f['hours']) <= MAX_HOURS else 1
        if valid_clock(f['start']):
            rows = [s for s in rows if is_available(s, day, f['start'], hours)[0]]
        else:
            rows = [s for s in rows if str(day.weekday()) in s['days'].split(',')]
    keep = {k: f[k] for k in ('day', 'start', 'hours') if f[k]} if day else {}     # carry the chosen time to the booking form
    return render_template('sitters/sitters.html', sitters=rows, f=f, keep=('?' + urlencode(keep)) if keep else '')


@app.route('/sitters/<int:sitter_id>', methods=['GET', 'POST'])
def sitter(sitter_id):
    me = current_user()
    item = query(SITTERS_SQL + ' WHERE s.user_id = ?', (sitter_id,), one=True) or abort(404)
    public = item['status'] == 'approved' and item['is_active']
    if not public and not (me and (me['role'] == 'admin' or me['id'] == sitter_id)):
        abort(404)
    children = query('SELECT * FROM children WHERE parent_id = ? ORDER BY birth_date DESC', (me['id'],)) if me and me['role'] == 'parent' else []
    form = {'day': request.args.get('day', ''), 'start_time': request.args.get('start', ''), 'hours': request.args.get('hours', '3'),
            'children': [], 'address': (me['address'] or '') if me else '', 'notes': ''}
    if request.method == 'POST':                     # «حجز موعد» (+ اختيار الأطفال والموعد)
        if not me:
            return redirect(url_for('login', next=request.path))
        if me['role'] != 'parent' or not public:
            abort(403)
        form = form_values('day', 'start_time', 'hours', 'address', 'notes')
        own = {c['id'] for c in children}
        form['children'] = [int(c) for c in request.form.getlist('children') if c.isdigit() and int(c) in own]
        day = parse_day(form['day'])
        hours = int(form['hours']) if form['hours'].isdigit() else 0
        errors = []
        if not day or day < date.today():
            errors.append('اختار تاريخ من النهارده ورايح.')
        elif day > date.today() + timedelta(days=60):
            errors.append('الحجز متاح لحد شهرين قدام بس.')
        if not valid_clock(form['start_time']):
            errors.append('اختار ميعاد البداية.')
        elif day == date.today() and minutes(form['start_time']) < datetime.now().hour * 60 + datetime.now().minute + 60:
            errors.append('الحجز في نفس اليوم لازم يكون بعد ساعة على الأقل من دلوقتي.')
        if not 1 <= hours <= MAX_HOURS:
            errors.append(f'عدد الساعات من 1 لـ {MAX_HOURS}.')
        if not form['children']:
            errors.append('اختار طفل واحد على الأقل.' if children else 'ضيف بيانات طفلك الأول من «أطفالي».')
        elif len(form['children']) > item['max_children']:
            errors.append(f'الجليسة دي بتاخد لحد {item["max_children"]} أطفال في الزيارة.')
        if not 5 <= len(form['address']) <= 200:
            errors.append('اكتب عنوان البيت بالتفصيل.')
        if not errors:
            free, reason = is_available(item, day, form['start_time'], hours)
            if not free:
                errors.append(reason)
        if errors:
            flash_errors(errors)
        else:
            cost = booking_cost(item['hourly_rate'], hours, len(form['children']))
            discount = round(cost * FIRST_BOOKING_DISCOUNT / 100) if is_first_booking(me['id']) else 0
            db, stamp = get_db(), now_text()
            with db:                                    # check the slot again inside the transaction, then save
                clash = db.execute('''SELECT 1 FROM bookings WHERE sitter_id = ? AND day = ? AND status IN ('pending', 'confirmed')
                                      AND ? < (CAST(substr(start_time, 1, 2) AS INTEGER) * 60 + CAST(substr(start_time, 4, 2) AS INTEGER) + hours * 60)
                                      AND (CAST(substr(start_time, 1, 2) AS INTEGER) * 60 + CAST(substr(start_time, 4, 2) AS INTEGER)) < ?''',
                                   (sitter_id, day.isoformat(), minutes(form['start_time']), minutes(form['start_time']) + hours * 60)).fetchone()
                if clash:
                    booking_id = None
                else:
                    booking_id = db.execute('''INSERT INTO bookings (parent_id, sitter_id, day, start_time, hours, rate, cost, discount, address,
                                               notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                            (me['id'], sitter_id, day.isoformat(), form['start_time'], hours, item['hourly_rate'],
                                             cost - discount, discount, form['address'], form['notes'][:500] or None, stamp, stamp)).lastrowid
                    for child_id in form['children']:
                        db.execute('INSERT INTO booking_children (booking_id, child_id) VALUES (?, ?)', (booking_id, child_id))
            if not booking_id:
                flash('للأسف حد سبقك وحجز الميعاد ده. جرّب ميعاد تاني.', 'error')
            else:
                if not me['address']:
                    execute('UPDATE users SET address = ? WHERE id = ?', (form['address'], me['id']))
                notify(sitter_id, f'طلب حجز جديد {booking_code(booking_id)} من {me["name"]}: {nice_date(day.isoformat())} الساعة {nice_clock(form["start_time"])}.',
                       url_for('booking', booking_id=booking_id), 'fa-baby-carriage')
                flash(f'اتبعت طلب الحجز {booking_code(booking_id)}! هنبلغك أول ما الجليسة ترد.', 'success')
                return redirect(url_for('booking', booking_id=booking_id))
    reviews = query('''SELECT b.rating, b.review, b.rated_at, p.name AS parent_name FROM bookings b JOIN users p ON p.id = b.parent_id
                       WHERE b.sitter_id = ? AND b.rating IS NOT NULL ORDER BY b.rated_at DESC''', (sitter_id,))
    upcoming = query('''SELECT day, start_time, hours FROM bookings WHERE sitter_id = ? AND status IN ('pending', 'confirmed') AND day >= ?
                        ORDER BY day, start_time LIMIT 8''', (sitter_id, today_text()))
    return render_template('sitter/sitter.html', s=item, reviews=reviews, children=children, form=form, upcoming=upcoming, public=public,
                           first=me is not None and me['role'] == 'parent' and is_first_booking(me['id']))


@app.route('/how-it-works')
def about():
    return render_template('about/about.html', tips=TIPS)


# ---------------------------------------------------------------------------
# Bookings: one page for the parent, the sitter and the admin, with the actions of each
# ---------------------------------------------------------------------------

def load_booking(booking_id):
    """The booking, if the current user is its parent, its sitter or the admin (privacy risk factor)."""
    me = current_user()
    item = query(BOOKINGS_SQL + ' WHERE b.id = ?', (booking_id,), one=True) or abort(404)
    if me['role'] != 'admin' and me['id'] not in (item['parent_id'], item['sitter_id']):
        abort(404)
    return item


def set_status(booking_id, status, **fields):
    sets = ''.join(f', {key} = ?' for key in fields)
    execute(f'UPDATE bookings SET status = ?, updated_at = ?{sets} WHERE id = ?', (status, now_text(), *fields.values(), booking_id))


@app.route('/bookings')
@parent_required
def my_bookings():
    me = current_user()
    rows = query(BOOKINGS_SQL + " WHERE b.parent_id = ? ORDER BY b.status IN ('completed', 'cancelled'), b.day DESC, b.start_time", (me['id'],))
    stats = {'open': sum(1 for b in rows if b['status'] in ('pending', 'confirmed')), 'done': sum(1 for b in rows if b['status'] == 'completed'),
             'hours': sum(b['hours'] for b in rows if b['status'] == 'completed'),
             'spent': sum(b['cost'] for b in rows if b['status'] == 'completed')}
    return render_template('my_bookings/my_bookings.html', bookings=rows, kids=booking_children([b['id'] for b in rows]), stats=stats,
                           children_count=count('SELECT COUNT(*) FROM children WHERE parent_id = ?', (me['id'],)))


@app.route('/bookings/<int:booking_id>')
@login_required
def booking(booking_id):
    item = load_booking(booking_id)
    me = current_user()
    can_cancel = me['id'] == item['parent_id'] and item['status'] in ('pending', 'confirmed') and \
        starts_at(item) - datetime.now() > timedelta(hours=CANCEL_HOURS)
    started = datetime.now() >= starts_at(item)
    return render_template('booking/booking.html', b=item, children=booking_children([booking_id])[booking_id], can_cancel=can_cancel,
                           started=started, sitter=query('SELECT * FROM sitters WHERE user_id = ?', (item['sitter_id'],), one=True))


@app.route('/bookings/<int:booking_id>/cancel', methods=['POST'])
@login_required
def booking_cancel(booking_id):
    """The parent cancels (up to CANCEL_HOURS before), or the admin cancels any open booking."""
    item = load_booking(booking_id)
    me = current_user()
    reason = request.form.get('notes', '').strip()[:300] or None
    if me['role'] == 'admin' and item['status'] in ('pending', 'confirmed'):
        set_status(booking_id, 'cancelled', cancel_reason=reason, cancelled_by='admin')
        notify(item['parent_id'], f'الإدارة لغت الحجز {booking_code(booking_id)}.{" السبب: " + reason if reason else ""}',
               url_for('booking', booking_id=booking_id), 'fa-times-circle')
        notify(item['sitter_id'], f'الإدارة لغت الحجز {booking_code(booking_id)}.', url_for('booking', booking_id=booking_id), 'fa-times-circle')
    elif me['id'] == item['parent_id'] and item['status'] in ('pending', 'confirmed'):
        if starts_at(item) - datetime.now() <= timedelta(hours=CANCEL_HOURS):
            flash(f'الإلغاء متاح لحد قبل الزيارة بـ {CANCEL_HOURS} ساعات. كلّم الجليسة مباشرة.', 'error')
            return redirect(url_for('booking', booking_id=booking_id))
        set_status(booking_id, 'cancelled', cancel_reason=reason, cancelled_by='parent')
        notify(item['sitter_id'], f'{item["parent_name"]} لغى الحجز {booking_code(booking_id)} ({nice_date(item["day"])}).',
               url_for('booking', booking_id=booking_id), 'fa-times-circle')
    else:
        abort(403)
    flash('اتلغى الحجز.', 'success')
    return redirect(url_for('booking', booking_id=booking_id))


@app.route('/bookings/<int:booking_id>/respond', methods=['POST'])
@sitter_required
def booking_respond(booking_id):
    """«قبول الطلب أو رفضه» (+ تحديث حالة الحجز) → notification to the parent."""
    item = load_booking(booking_id)
    if item['sitter_id'] != current_user()['id'] or item['status'] != 'pending':
        abort(403)
    decision = request.form.get('decision')
    link = url_for('booking', booking_id=booking_id)
    if decision == 'accept':
        if datetime.now() >= starts_at(item):
            flash('ميعاد الحجز ده عدّى.', 'error')
            return redirect(link)
        set_status(booking_id, 'confirmed')
        notify(item['parent_id'], f'{item["sitter_name"]} أكدت الحجز {booking_code(booking_id)} يوم {nice_date(item["day"])} الساعة {nice_clock(item["start_time"])} 🎉',
               link, 'fa-check-circle')
        flash('اتأكد الحجز واتبلّغ ولي الأمر.', 'success')
    elif decision == 'reject':
        reason = request.form.get('notes', '').strip()[:300] or None
        set_status(booking_id, 'cancelled', cancel_reason=reason, cancelled_by='sitter')
        notify(item['parent_id'], f'{item["sitter_name"]} اعتذرت عن الحجز {booking_code(booking_id)}.{" السبب: " + reason if reason else ""} جرّب جليسة تانية.',
               url_for('sitters', day=item['day']), 'fa-times-circle')
        flash('اترفض الطلب واتبلّغ ولي الأمر.', 'success')
    else:
        abort(400)
    return redirect(link)


@app.route('/bookings/<int:booking_id>/complete', methods=['POST'])
@sitter_required
def booking_complete(booking_id):
    """The sitter marks the visit completed after it starts, with a short report for the parents."""
    item = load_booking(booking_id)
    if item['sitter_id'] != current_user()['id'] or item['status'] != 'confirmed':
        abort(403)
    if datetime.now() < starts_at(item):
        flash('تقدري تسجّلي الانتهاء بعد ما الزيارة تبدأ.', 'error')
        return redirect(url_for('booking', booking_id=booking_id))
    report = ','.join(key for key in request.form.getlist('report') if key in REPORT_ITEMS)
    set_status(booking_id, 'completed', report=report or None, report_note=request.form.get('report_note', '').strip()[:500] or None)
    notify(item['parent_id'], f'الزيارة {booking_code(booking_id)} خلصت، و{item["sitter_name"]} كتبت تقرير عن اليوم. متنساش تقيّمها ⭐',
           url_for('booking', booking_id=booking_id), 'fa-clipboard-check')
    flash('اتسجلت الزيارة مكتملة واتبعت التقرير لولي الأمر.', 'success')
    return redirect(url_for('booking', booking_id=booking_id))


@app.route('/bookings/<int:booking_id>/rate', methods=['POST'])
@parent_required
def booking_rate(booking_id):
    """«تقييم الجليسة» after the service."""
    item = load_booking(booking_id)
    if item['parent_id'] != current_user()['id'] or item['status'] != 'completed' or item['rated_at']:
        abort(403)
    rating = request.form.get('rating', type=int)
    if rating not in range(1, 6):
        flash('اختار عدد النجوم الأول.', 'error')
    else:
        execute('UPDATE bookings SET rating = ?, review = ?, rated_at = ? WHERE id = ?',
                (rating, request.form.get('review', '').strip()[:600] or None, now_text(), booking_id))
        notify(item['sitter_id'], f'{item["parent_name"]} قيّمك بـ {rating} نجوم على الزيارة {booking_code(booking_id)}.',
               url_for('booking', booking_id=booking_id), 'fa-star')
        flash('شكرًا على تقييمك! كده بتساعد أسر تانية تختار صح.', 'success')
    return redirect(url_for('booking', booking_id=booking_id))


# ---------------------------------------------------------------------------
# Parent: children, notifications, profile
# ---------------------------------------------------------------------------

@app.route('/children', methods=['GET', 'POST'])
@parent_required
def children():
    """«يملك»: the parent's children with their special notes."""
    me = current_user()
    editing = query('SELECT * FROM children WHERE id = ? AND parent_id = ?', (request.values.get('edit', type=int) or 0, me['id']), one=True)
    form = form_values('name', 'birth_date', 'gender', 'notes')
    if request.method == 'POST':
        errors = []
        birth = parse_day(form['birth_date'])
        if not 2 <= len(form['name']) <= 40:
            errors.append('اكتب اسم الطفل.')
        if not birth or birth > date.today() or birth < date.today().replace(year=date.today().year - 14):
            errors.append('تاريخ الميلاد لازم يكون لطفل أقل من 14 سنة.')
        if form['gender'] not in ('boy', 'girl'):
            form['gender'] = 'boy'
        if not editing and count('SELECT COUNT(*) FROM children WHERE parent_id = ?', (me['id'],)) >= 8:
            errors.append('أقصى عدد 8 أطفال.')
        if errors:
            flash_errors(errors)
        else:
            values = (form['name'], birth.isoformat(), form['gender'], form['notes'][:500] or None)
            if editing:
                execute('UPDATE children SET name = ?, birth_date = ?, gender = ?, notes = ? WHERE id = ?', values + (editing['id'],))
                flash(f'اتعدّلت بيانات {form["name"]}.', 'success')
            else:
                execute('INSERT INTO children (parent_id, name, birth_date, gender, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                        (me['id'],) + values + (now_text(),))
                flash(f'اتضاف {form["name"]}. 💜', 'success')
            return redirect(safe_back(url_for('children')))
    elif editing:
        form = {key: editing[key] or '' for key in ('name', 'birth_date', 'gender', 'notes')}
    else:
        form['gender'] = form['gender'] or 'boy'
    rows = query('''SELECT c.*, (SELECT COUNT(*) FROM booking_children bc JOIN bookings b ON b.id = bc.booking_id
                    WHERE bc.child_id = c.id AND b.status = 'completed') AS visits FROM children c WHERE c.parent_id = ? ORDER BY c.birth_date DESC''',
                 (me['id'],))
    return render_template('children/children.html', children=rows, form=form, editing=editing)


@app.route('/children/<int:child_id>/delete', methods=['POST'])
@parent_required
def child_delete(child_id):
    item = query('SELECT * FROM children WHERE id = ? AND parent_id = ?', (child_id, current_user()['id']), one=True) or abort(404)
    if query('''SELECT 1 FROM booking_children bc JOIN bookings b ON b.id = bc.booking_id
                WHERE bc.child_id = ? AND b.status IN ('pending', 'confirmed')''', (child_id,), one=True):
        flash(f'{item["name"]} عنده حجز مفتوح. الغي الحجز الأول.', 'error')
    else:
        execute('DELETE FROM children WHERE id = ?', (child_id,))
        flash(f'اتشال {item["name"]} من القائمة.', 'success')
    return redirect(url_for('children'))


@app.route('/notifications')
@login_required
def notifications():
    me = current_user()
    rows = query('SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 60', (me['id'],))
    execute('UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0', (me['id'],))
    return render_template('notifications/notifications.html', items=rows)


@app.route('/me', methods=['GET', 'POST'])
@login_required
def my_profile():
    me = current_user()
    if request.method == 'POST':
        form = form_values('name', 'phone', 'area', 'address', 'emergency_phone', 'current_password', 'new_password')
        errors = []
        if not 3 <= len(form['name']) <= 60:
            errors.append('الاسم لازم يكون من 3 لـ 60 حرف.')
        if form['phone'] and not valid_phone(form['phone']):
            errors.append('رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['emergency_phone'] and not valid_phone(form['emergency_phone']):
            errors.append('رقم الطوارئ لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['area'] and form['area'] not in AREAS:
            errors.append('اختار منطقة من القائمة.')
        if form['new_password']:
            if not check_password_hash(me['password_hash'], form['current_password']):
                errors.append('كلمة المرور الحالية غلط.')
            elif len(form['new_password']) < PASSWORD_MIN:
                errors.append(f'كلمة المرور الجديدة لازم تكون {PASSWORD_MIN} حروف على الأقل.')
        if errors:
            flash_errors(errors)
        else:
            execute('UPDATE users SET name = ?, phone = ?, area = ?, address = ?, emergency_phone = ? WHERE id = ?',
                    (form['name'], form['phone'], form['area'] or None, form['address'][:200] or None, form['emergency_phone'] or None, me['id']))
            if form['new_password']:
                execute('UPDATE users SET password_hash = ? WHERE id = ?', (generate_password_hash(form['new_password']), me['id']))
            flash('اتحفظت بياناتك.', 'success')
            return redirect(url_for('my_profile'))
    return render_template('my_profile/my_profile.html')


# ---------------------------------------------------------------------------
# Sitter: requests dashboard and profile
# ---------------------------------------------------------------------------

@app.route('/sitter')
@sitter_required
def sitter_dashboard():
    """«عرض طلبات الحجز» and the sitter's week."""
    me, profile = current_user(), my_sitter()
    rows = query(BOOKINGS_SQL + ' WHERE b.sitter_id = ? ORDER BY b.day, b.start_time', (me['id'],))
    pending = [b for b in rows if b['status'] == 'pending']
    upcoming = [b for b in rows if b['status'] == 'confirmed']
    history = [b for b in reversed(rows) if b['status'] in ('completed', 'cancelled')][:10]
    earned = sum(b['cost'] for b in rows if b['status'] == 'completed')
    rate = commission_rate(profile)
    month = date.today().strftime('%Y-%m')
    stats = {'earned': earned, 'net': round(earned * (100 - rate) / 100), 'rate': rate,
             'month': sum(b['cost'] for b in rows if b['status'] == 'completed' and b['day'][:7] == month),
             'hours': sum(b['hours'] for b in rows if b['status'] == 'completed')}
    return render_template('sitter_dashboard/sitter_dashboard.html', profile=profile, pending=pending, upcoming=upcoming, history=history,
                           stats=stats, kids=booking_children([b['id'] for b in rows]), missing=missing_fields(profile))


SITTER_FIELDS = ('bio', 'years', 'hourly_rate', 'age', 'national_id', 'education', 'from_time', 'to_time', 'max_children')


@app.route('/sitter/profile', methods=['GET', 'POST'])
@sitter_required
def sitter_profile():
    """«إدارة الملف الشخصي». A rejected profile goes back to review after editing."""
    me, profile = current_user(), my_sitter()
    if request.method == 'POST':
        form = form_values('phone', 'area', *SITTER_FIELDS)
        form['skills'] = [k for k in request.form.getlist('skills') if k in SKILLS]
        form['days'] = [d for d in request.form.getlist('days') if d in [str(n) for n in range(7)]]
        errors = []
        if not valid_phone(form['phone']):
            errors.append('رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['area'] not in AREAS:
            errors.append('اختاري المنطقة.')
        for key, label, low, high in (('years', 'سنين الخبرة', 0, 50), ('hourly_rate', 'سعر الساعة', 20, 1000), ('age', 'السن', 18, 70),
                                      ('max_children', 'أقصى عدد أطفال', 1, MAX_CHILDREN)):
            if not form[key].isdigit() or not low <= int(form[key]) <= high:
                errors.append(f'{label} لازم يكون رقم من {low} لـ {high}.')
        if form['national_id'] and not re.fullmatch(r'\d{14}', form['national_id']):
            errors.append('الرقم القومي 14 رقم.')
        if not valid_clock(form['from_time']) or not valid_clock(form['to_time']) or minutes(form['from_time']) >= minutes(form['to_time']):
            errors.append('مواعيد الشغل مش صحيحة (البداية قبل النهاية).')
        if not form['days']:
            errors.append('اختاري يوم شغل واحد على الأقل.')
        photo, photo_error = save_image(request.files.get('photo'))
        if photo_error:
            errors.append(photo_error)
        if errors:
            delete_image(photo)
            flash_errors(errors)
        else:
            execute('UPDATE users SET phone = ?, area = ? WHERE id = ?', (form['phone'], form['area'], me['id']))
            execute('''UPDATE sitters SET bio = ?, years = ?, hourly_rate = ?, age = ?, national_id = ?, education = ?, from_time = ?, to_time = ?,
                       max_children = ?, skills = ?, days = ? WHERE user_id = ?''',
                    (form['bio'][:800], int(form['years']), int(form['hourly_rate']), int(form['age']), form['national_id'] or None,
                     form['education'][:100] or None, form['from_time'], form['to_time'], int(form['max_children']), ','.join(form['skills']),
                     ','.join(form['days']), me['id']))
            if photo:
                execute('UPDATE sitters SET photo = ? WHERE user_id = ?', (photo, me['id']))
                delete_image(profile['photo'])
            if profile['status'] == 'rejected':
                execute("UPDATE sitters SET status = 'pending', review_note = NULL WHERE user_id = ?", (me['id'],))
                notify_admins(f'{me["name"]} كمّلت بياناتها ومستنية المراجعة تاني.', url_for('admin_sitters'))
                flash('اتحفظ ملفك ورجع للإدارة تراجعه.', 'success')
            else:
                flash('اتحفظ ملفك.', 'success')
            return redirect(url_for('sitter_profile'))
    else:
        form = {key: '' if profile[key] is None else str(profile[key]) for key in SITTER_FIELDS}
        form.update(phone=profile['phone'], area=profile['area'] or '', skills=profile['skills'].split(','), days=profile['days'].split(','))
    return render_template('sitter_profile/sitter_profile.html', profile=profile, form=form, missing=missing_fields(profile))


# ---------------------------------------------------------------------------
# Register, login, logout
# ---------------------------------------------------------------------------

def safe_next(default):
    target = request.values.get('next', '')
    return target if target.startswith('/') and not target.startswith('//') else default


def home_for(user):
    return {'admin': url_for('admin_dashboard'), 'sitter': url_for('sitter_dashboard')}.get(user['role'], url_for('sitters'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    """«إنشاء حساب جديد»: a parent, or a sitter who then completes her profile and waits for approval."""
    if current_user():
        return redirect(url_for('index'))
    form = form_values('role', 'name', 'email', 'phone', 'area', 'password', 'confirm')
    if request.method == 'GET':
        form['role'] = 'sitter' if request.args.get('as') == 'sitter' else 'parent'
    if request.method == 'POST':
        errors = []
        if form['role'] not in ('parent', 'sitter'):
            errors.append('اختار نوع الحساب.')
        if not 3 <= len(form['name']) <= 60:
            errors.append('الاسم لازم يكون من 3 لـ 60 حرف.')
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', form['email']):
            errors.append('الإيميل مش صحيح.')
        elif query('SELECT 1 FROM users WHERE email = ?', (form['email'],), one=True):
            errors.append('الإيميل ده عليه حساب قبل كده. جرّب تسجّل دخول.')
        if not valid_phone(form['phone']):
            errors.append('رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['area'] not in AREAS:
            errors.append('اختار المنطقة.')
        if len(form['password']) < PASSWORD_MIN:
            errors.append(f'كلمة المرور لازم تكون {PASSWORD_MIN} حروف على الأقل.')
        elif form['password'] != form['confirm']:
            errors.append('كلمتين المرور مش زي بعض.')
        if errors:
            flash_errors(errors)
        else:
            user_id = execute('INSERT INTO users (name, email, phone, password_hash, role, area, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                              (form['name'], form['email'].lower(), form['phone'], generate_password_hash(form['password']), form['role'],
                               form['area'], now_text())).lastrowid
            session.clear()
            session['user_id'] = user_id
            if form['role'] == 'sitter':
                execute('INSERT INTO sitters (user_id) VALUES (?)', (user_id,))
                notify_admins(f'جليسة جديدة سجّلت: {form["name"]} ({form["area"]}).', url_for('admin_sitters'))
                flash('أهلًا بيكي! كمّلي ملفك (الخبرة، السعر، المواعيد، الرقم القومي) عشان الإدارة تراجعه.', 'success')
                return redirect(url_for('sitter_profile'))
            flash(f'أهلًا يا {first_name(form["name"])}! ضيف أطفالك الأول عشان تقدر تحجز.', 'success')
            return redirect(safe_next(url_for('children')))
    return render_template('register/register.html', form=form)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user():
        return redirect(home_for(current_user()))
    email = request.form.get('email', '').strip()
    if request.method == 'POST':
        user = query('SELECT * FROM users WHERE email = ?', (email,), one=True)
        if not user or not check_password_hash(user['password_hash'], request.form.get('password', '')):
            flash('الإيميل أو كلمة المرور غلط.', 'error')
        elif not user['is_active']:
            flash('الحساب ده موقوف. كلّم الإدارة.', 'error')
        else:
            session.clear()
            session['user_id'] = user['id']
            flash(f'أهلًا يا {first_name(user["name"])}!', 'success')
            return redirect(safe_next(home_for(user)))
    return render_template('login/login.html', email=email)


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('اتسجل خروجك. نشوفك تاني!', 'success')
    return redirect(url_for('index'))


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

@app.route('/admin')
@admin_required
def admin_dashboard():
    """«عرض التقارير والإحصائيات» (DFD 7.0)."""
    done = query("SELECT COALESCE(SUM(cost), 0) AS v, COALESCE(SUM(hours), 0) AS h FROM bookings WHERE status = 'completed'", one=True)
    stats = {'parents': count("SELECT COUNT(*) FROM users WHERE role = 'parent'"), 'children': count('SELECT COUNT(*) FROM children'),
             'sitters': count("SELECT COUNT(*) FROM sitters WHERE status = 'approved'"), 'pending': count("SELECT COUNT(*) FROM sitters WHERE status = 'pending'"),
             'bookings': count('SELECT COUNT(*) FROM bookings'), 'value': done['v'], 'hours': done['h'],
             'commission': round(done['v'] * COMMISSION / 100),
             'rating': query('SELECT ROUND(AVG(rating), 1) AS a FROM bookings', one=True)['a'] or 0}
    by_status = {row['status']: row['n'] for row in query('SELECT status, COUNT(*) AS n FROM bookings GROUP BY status')}
    by_area = query('''SELECT p.area, COUNT(*) AS n FROM bookings b JOIN users p ON p.id = b.parent_id GROUP BY p.area ORDER BY n DESC LIMIT 8''')
    by_day = {row['d']: row['n'] for row in query("SELECT CAST(strftime('%w', day) AS INTEGER) AS d, COUNT(*) AS n FROM bookings GROUP BY d")}
    week = [(WEEKDAYS[d], by_day.get((d + 1) % 7, 0)) for d in DAY_ORDER]          # strftime %w: 0 = Sunday
    top = query(SITTERS_SQL + PUBLIC + ' ORDER BY visits DESC, rating DESC LIMIT 5')
    low = query(SITTERS_SQL + ' WHERE rating IS NOT NULL AND rating < 3.5 ORDER BY rating')
    return render_template('admin_dashboard/admin_dashboard.html', stats=stats, by_status=by_status, by_area=by_area, week=week, top=top, low=low,
                           latest=query(BOOKINGS_SQL + ' ORDER BY b.id DESC LIMIT 6'))


@app.route('/admin/sitters')
@admin_required
def admin_sitters():
    """«اعتماد الجليسات» (+ مراجعة بيانات الجليسة)."""
    status = request.args.get('status', 'pending')
    sql, args = SITTERS_SQL, []
    if status in SITTER_STATUSES:
        sql += ' WHERE s.status = ?'
        args.append(status)
    rows = query(sql + ' ORDER BY u.id DESC', args)
    counts = {row['status']: row['n'] for row in query('SELECT status, COUNT(*) AS n FROM sitters GROUP BY status')}
    return render_template('admin_sitters/admin_sitters.html', sitters=rows, status=status, counts=counts,
                           missing={s['user_id']: missing_fields(s) for s in rows})


@app.route('/admin/sitters/<int:sitter_id>/review', methods=['POST'])
@admin_required
def admin_sitter_review(sitter_id):
    item = query(SITTERS_SQL + ' WHERE s.user_id = ?', (sitter_id,), one=True) or abort(404)
    decision = request.form.get('decision')
    note = request.form.get('notes', '').strip()[:300] or None
    if decision == 'approved':
        missing = missing_fields(item)
        if missing:
            flash('مينفعش تعتمدها قبل ما البيانات تكمل: ' + '، '.join(missing) + '.', 'error')
            return redirect(safe_back(url_for('admin_sitters')))
        execute("UPDATE sitters SET status = 'approved', review_note = NULL, approved_by = ?, approved_at = COALESCE(approved_at, ?) WHERE user_id = ?",
                (current_user()['id'], now_text(), sitter_id))
        notify(sitter_id, f'ملفك اتعتمد وبقيتي ظاهرة لأولياء الأمور 🎉 ومفيش عمولة عليكي أول {FREE_COMMISSION_DAYS} يوم.',
               url_for('sitter_dashboard'), 'fa-check-circle')
        flash(f'اتعتمدت {item["name"]}.', 'success')
    elif decision in ('rejected', 'suspended'):
        execute('UPDATE sitters SET status = ?, review_note = ? WHERE user_id = ?', (decision, note, sitter_id))
        if decision == 'rejected':
            notify(sitter_id, f'ملفك محتاج استكمال قبل الاعتماد.{" " + note if note else ""}', url_for('sitter_profile'), 'fa-edit')
        else:
            notify(sitter_id, f'حسابك اتوقف ومش هتظهري لأولياء الأمور.{" السبب: " + note if note else ""}', url_for('sitter_dashboard'), 'fa-pause-circle')
        flash(f'{"اترفض طلب" if decision == "rejected" else "اتوقفت"} {item["name"]}.', 'success')
    else:
        abort(400)
    return redirect(safe_back(url_for('admin_sitters')))


@app.route('/admin/users')
@admin_required
def admin_users():
    """«إدارة المستخدمين» (+ حذف أو إيقاف مستخدم)."""
    q = request.args.get('q', '').strip()
    role = request.args.get('role', '')
    sql, args = '''SELECT u.*, s.status AS sitter_status,
                          (SELECT COUNT(*) FROM bookings b WHERE b.parent_id = u.id OR b.sitter_id = u.id) AS bookings_count,
                          (SELECT COUNT(*) FROM children c WHERE c.parent_id = u.id) AS children_count
                   FROM users u LEFT JOIN sitters s ON s.user_id = u.id WHERE u.role != 'admin' ''', []
    if role in ('parent', 'sitter'):
        sql += ' AND u.role = ?'
        args.append(role)
    if q:
        sql += ' AND (u.name LIKE ? OR u.email LIKE ? OR u.phone LIKE ?)'
        args += [f'%{q}%'] * 3
    return render_template('admin_users/admin_users.html', users=query(sql + ' ORDER BY u.is_active, u.id DESC', args), q=q, role=role)


@app.route('/admin/users/<int:user_id>/toggle', methods=['POST'])
@admin_required
def admin_user_toggle(user_id):
    person = query("SELECT * FROM users WHERE id = ? AND role != 'admin'", (user_id,), one=True) or abort(404)
    execute('UPDATE users SET is_active = ? WHERE id = ?', (0 if person['is_active'] else 1, user_id))
    flash(f'اتوقف حساب {person["name"]}.' if person['is_active'] else f'رجع حساب {person["name"]} شغال.', 'success')
    return redirect(safe_back(url_for('admin_users')))


@app.route('/admin/users/<int:user_id>/delete', methods=['POST'])
@admin_required
def admin_user_delete(user_id):
    person = query("SELECT * FROM users WHERE id = ? AND role != 'admin'", (user_id,), one=True) or abort(404)
    photo = query('SELECT photo FROM sitters WHERE user_id = ?', (user_id,), one=True)
    execute('DELETE FROM users WHERE id = ?', (user_id,))      # their children, bookings and notifications go too
    if photo:
        delete_image(photo['photo'])
    flash(f'اتحذف حساب {person["name"]}.', 'success')
    return redirect(url_for('admin_users'))


@app.route('/admin/bookings')
@admin_required
def admin_bookings():
    """«البحث في الحجوزات حسب الحالة أو التاريخ»."""
    f = {key: request.args.get(key, '').strip() for key in ('status', 'day', 'q')}
    sql, args = BOOKINGS_SQL + ' WHERE 1 = 1', []
    if f['status'] in STATUSES:
        sql += ' AND b.status = ?'
        args.append(f['status'])
    if parse_day(f['day']):
        sql += ' AND b.day = ?'
        args.append(f['day'])
    if f['q']:
        sql += ' AND (p.name LIKE ? OR s.name LIKE ? OR b.id = ?)'
        args += [f'%{f["q"]}%'] * 2 + [int(re.sub(r'\D', '', f['q']) or 0)]
    counts = {row['status']: row['n'] for row in query('SELECT status, COUNT(*) AS n FROM bookings GROUP BY status')}
    return render_template('admin_bookings/admin_bookings.html', bookings=query(sql + ' ORDER BY b.day DESC, b.start_time DESC', args), f=f, counts=counts)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

ERRORS = {
    400: ('الطلب مش مكتمل', 'يمكن الصفحة فضلت مفتوحة كتير. حدّث الصفحة وجرّب تاني.'),
    403: ('مش مسموح', 'الصفحة أو العملية دي مش متاحة لحسابك.'),
    404: ('الصفحة مش موجودة', 'يمكن الرابط غلط أو الصفحة اتشالت.'),
    413: ('الصورة كبيرة', 'أكبر حجم للصورة 5 ميجا.'),
}


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def show_error(error):
    title, text = ERRORS[error.code]
    return render_template('error/error.html', code=error.code, title=title, text=text), error.code


init_db()

if __name__ == '__main__':
    app.run(debug=True)
