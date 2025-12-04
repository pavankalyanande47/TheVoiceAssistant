
import sqlite3
import os
from datetime import datetime
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class Database:
    def __init__(self, db_path="speechbot_saas.db"):
        self.db_path = db_path
        self.conn = None
        self.connect()
        self.init_database()
    
    def connect(self):
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            logger.info("Connected to SQLite database successfully")
        except Exception as e:
            logger.error(f"Could not connect to SQLite database: {e}")
            raise
    
    def init_database(self):
        """Initialize database with required tables"""
        logger.info("🔄 Initializing database...")
        
        try:
            cursor = self.conn.cursor()
            
            # Clients table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS clients (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password TEXT NOT NULL,
                    website TEXT NOT NULL,
                    mobile TEXT,
                    business_type TEXT,
                    location TEXT,
                    pan TEXT,
                    tan TEXT,
                    subscription_plan TEXT DEFAULT 'trial',
                    subscription_start DATETIME,
                    subscription_end DATETIME,
                    questions_allowed INTEGER DEFAULT 5,
                    questions_used INTEGER DEFAULT 0,
                    user_hits_allowed INTEGER DEFAULT 50,
                    user_hits_used INTEGER DEFAULT 0,
                    modifications_used INTEGER DEFAULT 0,
                    is_active BOOLEAN DEFAULT 1,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Admins table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS admins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password TEXT NOT NULL,
                    mobile TEXT,
                    is_active BOOLEAN DEFAULT 1,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Questions table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id INTEGER NOT NULL,
                    website TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_by TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (client_id) REFERENCES clients (id)
                )
            ''')
            
            # Question stats table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS question_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id INTEGER NOT NULL,
                    website TEXT NOT NULL,
                    question_id INTEGER,
                    question_text TEXT NOT NULL,
                    count INTEGER DEFAULT 1,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (client_id) REFERENCES clients (id),
                    FOREIGN KEY (question_id) REFERENCES questions (id)
                )
            ''')
            
            # Question requests table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS question_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id INTEGER NOT NULL,
                    website TEXT NOT NULL,
                    question_id INTEGER,
                    question TEXT,
                    answer TEXT,
                    request_type TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    admin_notes TEXT,
                    created_by TEXT NOT NULL,
                    created_by_type TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (client_id) REFERENCES clients (id)
                )
            ''')
            
            # Subscriptions table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id INTEGER NOT NULL,
                    plan TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    razorpay_payment_id TEXT,
                    razorpay_order_id TEXT,
                    start_date DATETIME,
                    end_date DATETIME,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (client_id) REFERENCES clients (id)
                )
            ''')
            
            # Notifications table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    user_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    type TEXT NOT NULL,
                    data TEXT,
                    is_read BOOLEAN DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Logs table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    user_type TEXT NOT NULL,
                    client_id INTEGER,
                    details TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Password reset OTPs table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS password_reset_otps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL,
                    otp TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    verified BOOLEAN DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    expires_at DATETIME
                )
            ''')
            
            self.conn.commit()
            
            # Create indexes
            self.create_indexes()
            
            # Create default admin
            self.create_default_admin()
            
            logger.info("🎉 Database initialization completed!")
            
        except Exception as e:
            logger.error(f"Error initializing database: {e}")
            raise
    
    def create_indexes(self):
        """Create necessary indexes for better performance"""
        try:
            cursor = self.conn.cursor()
            
            # Clients indexes
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_clients_email ON clients(email)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_clients_website ON clients(website)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_clients_subscription_plan ON clients(subscription_plan)')
            
            # Questions indexes
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_questions_client_id ON questions(client_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_questions_website ON questions(website)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_questions_created_at ON questions(created_at)')
            
            # Question stats indexes
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_question_stats_client_id ON question_stats(client_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_question_stats_question_id ON question_stats(question_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_question_stats_count ON question_stats(count)')
            
            # Question requests indexes
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_question_requests_client_id ON question_requests(client_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_question_requests_status ON question_requests(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_question_requests_created_at ON question_requests(created_at)')
            
            # Notifications indexes
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_notifications_user_id ON notifications(user_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_notifications_is_read ON notifications(is_read)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_notifications_created_at ON notifications(created_at)')
            
            self.conn.commit()
            logger.info("✅ Database indexes created successfully")
            
        except Exception as e:
            logger.error(f"Error creating indexes: {e}")
    
    def create_default_admin(self):
        """Create default admin user if none exists"""
        try:
            from auth import get_password_hash
            
            cursor = self.conn.cursor()
            
            # Check if admin already exists
            cursor.execute("SELECT id FROM admins WHERE email = ?", ("admin@speechbot.com",))
            existing_admin = cursor.fetchone()
            
            if not existing_admin:
                hashed_password = get_password_hash("admin123")
                cursor.execute('''
                    INSERT INTO admins (name, email, password, mobile, created_at)
                    VALUES (?, ?, ?, ?, ?)
                ''', (
                    "System Admin",
                    "admin@speechbot.com",
                    hashed_password,
                    "+911111111111",
                    datetime.utcnow()
                ))
                self.conn.commit()
                logger.info("✅ Created default admin: admin@speechbot.com / admin123")
            else:
                logger.info("✅ Default admin already exists")
                
        except Exception as e:
            logger.error(f"Error creating default admin: {e}")
    
    def execute_query(self, query, params=()):
        """Execute a query and return cursor"""
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        return cursor
    
    def execute_insert(self, query, params=()):
        """Execute an insert query and return last row id"""
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        self.conn.commit()
        return cursor.lastrowid
    
    def execute_update(self, query, params=()):
        """Execute an update query"""
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        self.conn.commit()
        return cursor.rowcount
    
    def fetch_one(self, query, params=()):
        """Fetch a single row"""
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        return cursor.fetchone()
    
    def fetch_all(self, query, params=()):
        """Fetch all rows"""
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        return cursor.fetchall()
    
    def close(self):
        """Close the database connection"""
        if self.conn:
            self.conn.close()

# Global database instance
db = Database()