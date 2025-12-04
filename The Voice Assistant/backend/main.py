from fastapi import FastAPI, HTTPException, Depends, Header, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from sentence_transformers import SentenceTransformer, util
import numpy as np
from datetime import datetime, timedelta
import razorpay
import os
import random
from database import db
from models import *
from auth import *
from llm_service import llm_service
from fastapi.responses import FileResponse
import base64
from email_service import email_service, get_welcome_email_template, get_password_reset_email_template
import secrets
import string
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from gtts import gTTS
import tempfile
from googletrans import Translator
import re
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="TVA-The Voice Assistant", version="1.0.0")

# Configuration from auth.py
SECRET_KEY = "your-secret-key-here-change-in-production"
RAZORPAY_KEY_ID = "your-razorpay-key-id"
RAZORPAY_KEY_SECRET = "your-razorpay-key-secret"

# Dynamic CORS origins
cors_origins = [
    "https://pavankalyanande47.github.io",
    "http://localhost:3000",
    "https://adminorbit.batalks.in",
    "https://fidgetingly-testable-christoper.ngrok-free.dev",
    "*"  # For testing, remove in production
]

def get_cors_origins():
    """Get dynamic CORS origins including client websites"""
    try:
        clients = db.fetch_all("SELECT website FROM clients WHERE website IS NOT NULL AND website != ''")
        
        dynamic_origins = cors_origins.copy()
        for client in clients:
            website = client['website'].strip()
            if website:
                if not website.startswith(('http://', 'https://')):
                    dynamic_origins.append(f"https://{website}")
                    dynamic_origins.append(f"http://{website}")
                else:
                    dynamic_origins.append(website)
        
        return list(set(dynamic_origins))
    except Exception as e:
        logger.error(f"Error loading CORS origins: {e}")
        return cors_origins

# CORS middleware with dynamic origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/translate")
async def translate_text(translation_data: dict):
    text = translation_data.get("text")
    source_lang = translation_data.get("source_lang", "en")
    target_lang = translation_data.get("target_lang", "te")
    
    if not text:
        raise HTTPException(status_code=400, detail="Text is required")
    
    try:
        # Map language codes for Google Translate
        lang_map = {
            'en': 'en',
            'hi': 'hi',
            'te': 'te'
        }
        
        source_lang_code = lang_map.get(source_lang, 'en')
        target_lang_code = lang_map.get(target_lang, 'te')
        
        # For Telugu to English translation, handle special cases
        if source_lang == 'te' and target_lang == 'en':
            # Try multiple translation services or fallback
            try:
                translator = Translator()
                translation = translator.translate(text, src='te', dest='en')
                return {"translated_text": translation.text}
            except:
                # Fallback to simple word mapping for common Telugu phrases
                common_phrases = {
                    "స్వాగతం": "Welcome",
                    "ధన్యవాదాలు": "Thank you",
                    "క్షమించండి": "Sorry",
                    "సహాయం": "Help",
                    "ప్రశ్న": "Question",
                    "సమాధానం": "Answer"
                }
                # Simple word-by-word translation fallback
                translated_words = []
                for word in text.split():
                    if word in common_phrases:
                        translated_words.append(common_phrases[word])
                    else:
                        translated_words.append(word)
                return {"translated_text": " ".join(translated_words)}
        else:
            translator = Translator()
            translation = translator.translate(text, src=source_lang_code, dest=target_lang_code)
            return {"translated_text": translation.text}
            
    except Exception as e:
        logger.error(f"Translation error: {e}")
        # Return original text as fallback
        return {"translated_text": text}

# ... [Previous code] ...

@app.post("/tts")
async def tts(req: TTSRequest):
    text = req.text.strip()
    lang = req.lang.lower()
    
    try:
        # Map language codes for gTTS
        lang_map = {
            'en': 'en',
            'hi': 'hi',
            'te': 'te'
        }
        
        lang_code = lang_map.get(lang, 'en')
        
        # For Telugu, ensure we have proper text
        if lang == 'te':
            # Clean and validate Telugu text
            text = clean_telugu_text(text, lang)
            if not text:
                raise HTTPException(status_code=400, detail="Invalid Telugu text provided")
            
            # Check if text contains Telugu characters
            if not contains_telugu(text):
                logger.warning(f"Text may not be valid Telugu: {text}")
                # Still try to speak it
        
        # Create temp file
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
        
        try:
            tts = gTTS(text=text, lang=lang_code, slow=False)
            tts.save(tmp.name)
            
            # Verify file was created
            if os.path.getsize(tmp.name) == 0:
                raise Exception("Empty TTS file generated")
                
        except Exception as e:
            logger.error(f"gTTS error for language {lang_code}: {e}")
            
            # Fallback for Telugu - use English with slower speed
            if lang == 'te':
                logger.info("Using English fallback for Telugu TTS")
                # Translate to English first
                try:
                    translator = Translator()
                    translation = translator.translate(text, src='te', dest='en')
                    english_text = translation.text
                    
                    # Create English TTS as fallback
                    tts = gTTS(text=english_text, lang='en', slow=True)
                    tts.save(tmp.name)
                except:
                    # Ultimate fallback
                    tts = gTTS(text="Unable to speak in Telugu. Please try English.", lang='en', slow=False)
                    tts.save(tmp.name)
            else:
                # For other languages, try English fallback
                tts = gTTS(text=text, lang='en', slow=False)
                tts.save(tmp.name)
        
        return FileResponse(tmp.name, media_type="audio/mpeg", 
                          headers={"Content-Disposition": f"attachment; filename=speech_{lang}.mp3"})
        
    except Exception as e:
        logger.error(f"TTS error: {e}")
        raise HTTPException(status_code=500, detail=f"TTS conversion failed: {str(e)}")

def clean_telugu_text(text, lang='te'):
    """Clean and validate Telugu text"""
    if not text:
        return ""
    
    # Remove extra whitespace
    text = ' '.join(text.split())
    
    # Remove non-Telugu/English characters (keep basic punctuation)
    # Telugu Unicode range: 0C00-0C7F
    cleaned = []
    for char in text:
        # Check if character is Telugu, English, or basic punctuation
        if ('\u0C00' <= char <= '\u0C7F' or  # Telugu
            'A' <= char <= 'Z' or 'a' <= char <= 'z' or  # English
            char in ' .,!?;:-"\'' or  # Basic punctuation
            '0' <= char <= '9'):  # Numbers
            cleaned.append(char)
    
    cleaned_text = ''.join(cleaned)
    
    # If after cleaning we have no Telugu characters, return empty
    if lang == 'te' and cleaned_text and not contains_telugu(cleaned_text):
        return ""
    
    return cleaned_text

def contains_telugu(text):
    """Check if text contains Telugu characters"""
    for char in text:
        if '\u0C00' <= char <= '\u0C7F':
            return True
    return False

# ... [Rest of the code] ...
# Inlize models
model = SentenceTransformer('all-MiniLM-L6-v2')

# Razorpay setup
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# Helper function to get plan limits
def get_plan_limits(plan):
    """Get the limits for each subscription plan"""
    plan_limits = {
        "trial": {
            "questions_allowed": 50,
            "user_hits_allowed": 510,
            "duration_days": 200
        },
        "monthly": {
            "questions_allowed": 15,
            "user_hits_allowed": 100,
            "duration_days": 30
        },
        "quarterly": {
            "questions_allowed": 70,
            "user_hits_allowed": 400,
            "duration_days": 90
        },
        "yearly": {
            "questions_allowed": 150,
            "user_hits_allowed": 1200,
            "duration_days": 365
        }
    }
    return plan_limits.get(plan, plan_limits["trial"])

# Centralized function to update client subscription
def update_client_subscription(client_id: str, new_plan: str, is_new_subscription: bool = False):
    """Update client subscription with all related fields"""
    try:
        # Get current client data
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (client_id,))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        # Get new plan limits
        plan_limits = get_plan_limits(new_plan)
        
        # Prepare update data
        current_time = datetime.utcnow()
        if is_new_subscription or new_plan == "trial":
            subscription_start = current_time
            subscription_end = current_time + timedelta(days=plan_limits["duration_days"])
        else:
            current_end = datetime.fromisoformat(client['subscription_end']) if client['subscription_end'] else current_time
            if current_end < current_time:
                subscription_start = current_time
                subscription_end = current_time + timedelta(days=plan_limits["duration_days"])
            else:
                subscription_start = datetime.fromisoformat(client['subscription_start']) if client['subscription_start'] else current_time
                subscription_end = current_end + timedelta(days=plan_limits["duration_days"])
        
        # Reset usage counters when changing from trial to paid plan
        questions_used = 0 if client['subscription_plan'] == "trial" and new_plan != "trial" else client['questions_used']
        user_hits_used = 0 if client['subscription_plan'] == "trial" and new_plan != "trial" else client['user_hits_used']
        
        # Apply the update
        db.execute_update('''
            UPDATE clients SET 
                subscription_plan = ?, 
                questions_allowed = ?, 
                user_hits_allowed = ?,
                subscription_start = ?,
                subscription_end = ?,
                questions_used = ?,
                user_hits_used = ?
            WHERE id = ?
        ''', (
            new_plan,
            plan_limits["questions_allowed"],
            plan_limits["user_hits_allowed"],
            subscription_start.isoformat(),
            subscription_end.isoformat(),
            questions_used,
            user_hits_used,
            client_id
        ))
        
        # Return the updated client data
        updated_client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (client_id,))
        return updated_client
        
    except Exception as e:
        logger.error(f"Error updating client subscription: {str(e)}")
        raise

# Function to sync subscription limits for all clients
def sync_all_clients_subscriptions():
    """Sync subscription limits for all clients based on their current plan"""
    try:
        clients = db.fetch_all("SELECT * FROM clients")
        synced_count = 0
        
        for client in clients:
            current_plan = client['subscription_plan']
            plan_limits = get_plan_limits(current_plan)
            
            # Check if limits need to be updated
            needs_update = (
                client['questions_allowed'] != plan_limits["questions_allowed"] or
                client['user_hits_allowed'] != plan_limits["user_hits_allowed"]
            )
            
            if needs_update:
                db.execute_update('''
                    UPDATE clients SET 
                        questions_allowed = ?, 
                        user_hits_allowed = ?
                    WHERE id = ?
                ''', (
                    plan_limits["questions_allowed"],
                    plan_limits["user_hits_allowed"],
                    client['id']
                ))
                synced_count += 1
                logger.info(f"Synced subscription limits for client: {client['email']}")
        
        logger.info(f"Subscription sync completed. Updated {synced_count} clients.")
        return synced_count
        
    except Exception as e:
        logger.error(f"Error syncing all client subscriptions: {str(e)}")
        return 0

# Add startup event
@app.on_event("startup")
async def startup_event():
    # Sync all client subscriptions on startup
    logger.info("🔄 Syncing all client subscriptions...")
    synced_count = sync_all_clients_subscriptions()
    logger.info(f"✅ Synced {synced_count} client subscriptions")
    
    # Update CORS origins with client websites
    logger.info("🔄 Updating CORS origins with client websites...")

# Dependency to get current user
async def get_current_user(authorization: str = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Authorization header missing")
    
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header format")
    
    token = authorization.split(" ")[1]
    if not token:
        raise HTTPException(status_code=401, detail="Token missing")
    
    payload = verify_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    
    user_type = payload.get("user_type")
    user_id = payload.get("user_id")
    
    if not user_type or not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    
    try:
        if user_type == "admin":
            user = db.fetch_one("SELECT * FROM admins WHERE id = ?", (user_id,))
        elif user_type == "client":
            user = db.fetch_one("SELECT * FROM clients WHERE id = ?", (user_id,))
        else:
            raise HTTPException(status_code=401, detail="Invalid user type")
        
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        
        user_dict = dict(user)
        user_dict["user_type"] = user_type
            
        return user_dict
        
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"User lookup failed: {str(e)}")

# Auth endpoints
@app.post("/signup")
async def signup(signup_data: SignupRequest):
    # Check if email already exists
    existing_client = db.fetch_one("SELECT id FROM clients WHERE email = ?", (signup_data.email,))
    if existing_client:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    # Check if website already exists for this email
    existing_website = db.fetch_one(
        "SELECT id FROM clients WHERE email = ? AND website = ?", 
        (signup_data.email, signup_data.website)
    )
    if existing_website:
        raise HTTPException(status_code=400, detail="Website already registered for this email")
    
    # Check if mobile already exists (if provided)
    if signup_data.mobile:
        existing_mobile = db.fetch_one("SELECT id FROM clients WHERE mobile = ?", (signup_data.mobile,))
        if existing_mobile:
            raise HTTPException(status_code=400, detail="Mobile number already registered")
    
    # Create client
    hashed_password = get_password_hash(signup_data.password)
    current_time = datetime.utcnow()
    
    client_id = db.execute_insert('''
        INSERT INTO clients (
            name, email, password, website, mobile, business_type, location, pan, tan, 
            subscription_plan, subscription_start, subscription_end, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        signup_data.name,
        signup_data.email,
        hashed_password,
        signup_data.website,
        signup_data.mobile,
        signup_data.business_type,
        signup_data.location,
        signup_data.pan,
        signup_data.tan,
        "trial",
        current_time.isoformat(),
        (current_time + timedelta(days=2)).isoformat(),
        current_time.isoformat()
    ))
    
    # Use centralized function to set up trial subscription
    update_client_subscription(str(client_id), "trial", is_new_subscription=True)
    
    # Send welcome email
    email_body = get_welcome_email_template(signup_data.name, signup_data.website)
    email_service.send_email(
        signup_data.email,
        "Welcome to TVA!",
        email_body,
        is_html=True
    )
    
    # Create log
    db.execute_insert('''
        INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        "client_signup",
        str(client_id),
        "client",
        str(client_id),
        f'{{"website": "{signup_data.website}", "mobile": "{signup_data.mobile}"}}',
        current_time.isoformat()
    ))
    
    return {"message": "Signup successful. Welcome email sent!", "client_id": client_id}

@app.post("/forgot-password")
async def forgot_password(forgot_data: ForgotPasswordRequest):
    # Check in all collections
    user = None
    user_type = None
    name = None
    
    # Check clients
    client = db.fetch_one("SELECT * FROM clients WHERE email = ?", (forgot_data.email,))
    if client:
        user = client
        user_type = "client"
        name = client['name']
    
    # Check admins
    if not user:
        admin = db.fetch_one("SELECT * FROM admins WHERE email = ?", (forgot_data.email,))
        if admin:
            user = admin
            user_type = "admin"
            name = admin['name']
    
    if not user:
        # Don't reveal that email doesn't exist for security
        return {"message": "If the email exists, a password reset OTP has been sent"}
    
    # Generate 6-digit OTP
    otp = str(random.randint(100000, 999999))
    
    # Store OTP in database (expires in 10 minutes)
    current_time = datetime.utcnow()
    expires_at = current_time + timedelta(minutes=10)
    
    db.execute_insert('''
        INSERT INTO password_reset_otps (email, otp, purpose, verified, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        forgot_data.email,
        otp,
        "password_reset",
        False,
        current_time.isoformat(),
        expires_at.isoformat()
    ))
    
    # Send password reset email
    email_body = get_password_reset_email_template(name, otp)
    email_service.send_email(
        forgot_data.email,
        "Password Reset OTP - SpeechBot",
        email_body,
        is_html=True
    )
    
    return {"message": "Password reset OTP sent to your email"}

@app.post("/reset-password")
async def reset_password(reset_data: ResetPasswordRequest):
    # Find the most recent OTP for this email
    otp_record = db.fetch_one('''
        SELECT * FROM password_reset_otps 
        WHERE email = ? AND purpose = ? AND verified = 0
        ORDER BY created_at DESC LIMIT 1
    ''', (reset_data.email, "password_reset"))
    
    if not otp_record:
        raise HTTPException(status_code=400, detail="No password reset request found")
    
    # Check if OTP is expired
    if datetime.utcnow() > datetime.fromisoformat(otp_record['expires_at']):
        raise HTTPException(status_code=400, detail="OTP has expired")
    
    # Verify OTP
    if otp_record['otp'] != reset_data.otp:
        raise HTTPException(status_code=400, detail="Invalid OTP")
    
    # Mark OTP as verified
    db.execute_update(
        "UPDATE password_reset_otps SET verified = 1 WHERE id = ?",
        (otp_record['id'],)
    )
    
    # Update password in the appropriate collection
    hashed_password = get_password_hash(reset_data.new_password)
    
    # Try to update in clients
    result = db.execute_update(
        "UPDATE clients SET password = ? WHERE email = ?",
        (hashed_password, reset_data.email)
    )
    
    # If not in clients, try admins
    if result == 0:
        result = db.execute_update(
            "UPDATE admins SET password = ? WHERE email = ?",
            (hashed_password, reset_data.email)
        )
    
    if result == 0:
        raise HTTPException(status_code=404, detail="User not found")
    
    return {"message": "Password reset successfully"}

# Login route
@app.post("/login")
async def login(login_data: LoginRequest):
    # Check in clients
    client = db.fetch_one("SELECT * FROM clients WHERE email = ?", (login_data.email,))
    if client and verify_password(login_data.password, client['password']):
        token = create_access_token(
            data={"user_id": str(client['id']), "user_type": "client"},
            expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        )
        return {"access_token": token, "token_type": "bearer", "user_type": "client"}
    
    # Check in admins
    admin = db.fetch_one("SELECT * FROM admins WHERE email = ?", (login_data.email,))
    if admin and verify_password(login_data.password, admin['password']):
        token = create_access_token(
            data={"user_id": str(admin['id']), "user_type": "admin"},
            expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        )
        return {"access_token": token, "token_type": "bearer", "user_type": "admin"}
    
    raise HTTPException(status_code=401, detail="Invalid credentials")

# User profile endpoints
@app.get("/profile")
async def get_profile(current_user: dict = Depends(get_current_user)):
    try:
        profile_data = {
            "name": current_user.get("name", ""),
            "email": current_user.get("email", ""),
            "mobile": current_user.get("mobile", ""),
            "website": current_user.get("website", ""),
            "business_type": current_user.get("business_type", ""),
            "location": current_user.get("location", ""),
            "pan": current_user.get("pan", ""),
            "tan": current_user.get("tan", ""),
            "user_type": current_user.get("user_type", "")
        }
        return profile_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching profile: {str(e)}")

@app.put("/profile")
async def update_profile(profile_data: dict, current_user: dict = Depends(get_current_user)):
    try:
        user_type = current_user["user_type"]
        
        update_fields = []
        update_values = []
        
        if "name" in profile_data:
            update_fields.append("name = ?")
            update_values.append(profile_data["name"])
        if "mobile" in profile_data:
            update_fields.append("mobile = ?")
            update_values.append(profile_data["mobile"])
        if "website" in profile_data and user_type == "client":
            update_fields.append("website = ?")
            update_values.append(profile_data["website"])
        if "business_type" in profile_data and user_type == "client":
            update_fields.append("business_type = ?")
            update_values.append(profile_data["business_type"])
        if "location" in profile_data and user_type == "client":
            update_fields.append("location = ?")
            update_values.append(profile_data["location"])
        if "pan" in profile_data and user_type == "client":
            update_fields.append("pan = ?")
            update_values.append(profile_data["pan"])
        if "tan" in profile_data and user_type == "client":
            update_fields.append("tan = ?")
            update_values.append(profile_data["tan"])
        
        if update_fields:
            table_name = "clients" if user_type == "client" else "admins"
            update_values.append(current_user["id"])
            
            query = f"UPDATE {table_name} SET {', '.join(update_fields)} WHERE id = ?"
            db.execute_update(query, update_values)
        
        return {"message": "Profile updated successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error updating profile: {str(e)}")

# Question stats endpoint for live updates
@app.get("/client/question-stats")
async def get_client_question_stats(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "client":
        raise HTTPException(status_code=403, detail="Access denied")
    
    try:
        client_id = current_user["id"]
        
        # Get valid questions count
        valid_questions_count = db.fetch_one(
            "SELECT COUNT(*) as count FROM questions WHERE client_id = ?", 
            (client_id,)
        )['count']
        
        # Get requested questions count (questions without answers in question_stats)
        requested_questions_count = db.fetch_one('''
            SELECT COUNT(*) as count FROM question_stats 
            WHERE client_id = ? AND question_id IS NULL
        ''', (client_id,))['count']
        
        # Get pending modification requests count
        pending_requests_count = db.fetch_one('''
            SELECT COUNT(*) as count FROM question_requests 
            WHERE client_id = ? AND status = 'pending'
        ''', (client_id,))['count']
        
        # Get user hits used
        client = db.fetch_one("SELECT user_hits_used FROM clients WHERE id = ?", (client_id,))
        user_hits_used = client['user_hits_used'] if client else 0
        
        return {
            "valid_questions_count": valid_questions_count,
            "requested_questions_count": requested_questions_count,
            "pending_requests_count": pending_requests_count,
            "user_hits_used": user_hits_used
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching question stats: {str(e)}")

# Client questions endpoints with sorting by count
@app.get("/client/questions")
async def get_client_questions(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "client":
        raise HTTPException(status_code=403, detail="Access denied")
    
    try:
        client_id = current_user["id"]
        
        # Get questions that have been asked by users, sorted by count in descending order
        question_stats = db.fetch_all('''
            SELECT qs.*, q.question, q.answer 
            FROM question_stats qs 
            LEFT JOIN questions q ON qs.question_id = q.id 
            WHERE qs.client_id = ? 
            ORDER BY qs.count DESC
        ''', (client_id,))
        
        questions = []
        for stat in question_stats:
            question_data = {
                "_id": stat['question_id'],
                "client_id": stat['client_id'],
                "question": stat['question'],
                "answer": stat['answer'],
                "asked_count": stat['count']
            }
            questions.append(question_data)
        
        return questions
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching questions: {str(e)}")

@app.get("/client/requested-questions")
async def get_requested_questions(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "client":
        raise HTTPException(status_code=403, detail="Access denied")
    
    try:
        client_id = current_user["id"]
        
        # Get questions that don't exist in the questions collection (requested questions)
        requested_questions = db.fetch_all('''
            SELECT * FROM question_stats 
            WHERE client_id = ? AND question_id IS NULL 
            ORDER BY count DESC
        ''', (client_id,))
        
        return [dict(q) for q in requested_questions]
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching requested questions: {str(e)}")

# Question modification request endpoint
@app.post("/client/question-modification-request")
async def client_question_modification_request(request_data: dict, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "client":
        raise HTTPException(status_code=403, detail="Access denied")
    
    try:
        client_id = current_user["id"]
        website = current_user.get("website", "")
        
        # Get client to check subscription
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (client_id,))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        # Check if client is on trial plan - modifications not allowed
        if client['subscription_plan'] == "trial":
            raise HTTPException(
                status_code=400, 
                detail="Question modifications are not allowed in trial plan. Please upgrade to a paid plan."
            )
        
        # Create modification request
        current_time = datetime.utcnow()
        request_id = db.execute_insert('''
            INSERT INTO question_requests 
            (client_id, website, question_id, question, answer, request_type, status, 
             admin_notes, created_by, created_by_type, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            client_id,
            website,
            request_data.get("question_id"),
            request_data["question"],
            request_data.get("answer", ""),
            request_data["request_type"],
            "pending",
            None,
            str(current_user["id"]),
            current_user["user_type"],
            current_time.isoformat(),
            current_time.isoformat()
        ))
        
        # Create notification for admins
        admins = db.fetch_all("SELECT * FROM admins")
        
        client_name = current_user.get("name", "Unknown Client")
        request_type_display = request_data["request_type"].replace("_", " ").title()
        
        for admin in admins:
            db.execute_insert('''
                INSERT INTO notifications 
                (user_id, user_type, title, message, type, data, is_read, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                admin['id'],
                "admin",
                f"Question {request_type_display} Request",
                f"Client {client_name} has requested to {request_data['request_type']} a question",
                "question_request",
                f'{{"request_id": "{request_id}", "client_id": "{client_id}", "client_name": "{client_name}", "request_type": "{request_data["request_type"]}", "question_id": "{request_data.get("question_id")}", "question": "{request_data["question"]}", "answer": "{request_data.get("answer", "")}", "created_by_type": "{current_user["user_type"]}"}}',
                False,
                current_time.isoformat()
            ))
        
        return {"message": f"Question {request_data['request_type']} request submitted successfully", "request_id": request_id}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating question modification request: {str(e)}")


# Add this function
def is_language_specific_question(question: str, language: str) -> bool:
    """Check if the question is specific to the organization or language"""
    # Language-specific keywords that indicate organization-related questions
    language_keywords = {
        'en': ['my', 'our', 'company', 'organization', 'business', 'product', 'service', 
               'price', 'cost', 'contact', 'address', 'hours', 'timing'],
        'hi': ['मेरा', 'हमारा', 'कंपनी', 'संगठन', 'व्यवसाय', 'उत्पाद', 'सेवा',
               'मूल्य', 'लागत', 'संपर्क', 'पता', 'समय', 'घंटे'],
        'te': ['నా', 'మా', 'కంపెనీ', 'సంస్థ', 'వ్యాపారం', 'ఉత్పత్తి', 'సేవ',
               'ధర', 'ఖర్చు', 'సంప్రదించండి', 'చిరునామా', 'సమయం', 'గంటలు']
    }
    
    question_lower = question.lower()
    keywords = language_keywords.get(language, language_keywords['en'])
    
    # Check for organization-specific keywords
    for keyword in keywords:
        if keyword in question_lower:
            return True
    
    # Check for website/company name mentions (these would be organization-specific)
    # This would need client-specific customization
    
    return False

# Modify the speechbot query endpoint to use this function
@app.post("/speechbot/query")
async def speechbot_query(query_data: dict):
    website = query_data.get("website")
    question = query_data.get("question")
    language = query_data.get("language", "en")
    
    logger.info(f"Query received - Website: {website}, Language: {language}, Question: {question}")
    
    if not website or not question:
        raise HTTPException(status_code=400, detail="Website and question are required")
    
    client = db.fetch_one("SELECT * FROM clients WHERE website = ?", (website,))
    if not client:
        return {"answer": "Client not found"}
    
    # Enhanced subscription check with user hits
    current_time = datetime.utcnow()
    subscription_end = datetime.fromisoformat(client['subscription_end']) if client['subscription_end'] else current_time
    
    if current_time > subscription_end:
        return {"answer": "Subscription expired. Please renew your subscription to use TVA."}
    
    # Check user hits limit
    user_hits_used = client['user_hits_used']
    user_hits_allowed = client['user_hits_allowed']
    
    if user_hits_used >= user_hits_allowed:
        return {"answer": "User hits limit reached. Please upgrade your plan to continue using TVA."}
    
    # Check if client is active
    if not client['is_active']:
        return {"answer": "Account is inactive. Please contact support."}
    
    # Get all questions for this client
    questions = db.fetch_all("SELECT * FROM questions WHERE client_id = ?", (client['id'],))
    
    # Prepare context data for LLM
    context_data = []
    for q in questions:
        context_data.append({
            "question": q['question'],
            "answer": q['answer']
        })
    
    # Prepare client context for organization relevance check
    client_context = f"{client['name']} - {client['business_type']} - {client['location']}"
    
    # Check if this is an organization-specific question
    is_org_question = is_language_specific_question(question, language)
    
    # Generate answer using LLM
    answer, should_count_hit = llm_service.generate_answer(question, context_data, client_context)
    
    # Track question usage (always track for analytics)
    db.execute_insert('''
        INSERT OR REPLACE INTO question_stats 
        (client_id, website, question_text, count, created_at, updated_at)
        VALUES (?, ?, ?, COALESCE((SELECT count FROM question_stats WHERE client_id = ? AND question_text = ?), 0) + 1, ?, ?)
    ''', (
        client['id'],
        website,
        question,
        client['id'],
        question,
        current_time.isoformat(),
        current_time.isoformat()
    ))
    
    # Only increment user hits for organization-related questions
    # For non-organization questions (greetings, general questions), don't count as user hits
    if should_count_hit and is_org_question:
        db.execute_update(
            "UPDATE clients SET user_hits_used = user_hits_used + 1 WHERE id = ?",
            (client['id'],)
        )
        logger.info(f"User hit counted for client {client['id']} - Organization question")
    else:
        logger.info(f"User hit NOT counted - Generic/Language test question")
    
    return {"answer": answer}


# Admin Question Management endpoints
@app.post("/admin/questions")
async def admin_add_question(question_data: dict, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        client_id = question_data.get("client_id")
        if not client_id:
            raise HTTPException(status_code=400, detail="Client ID is required")
        
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (client_id,))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        # Enhanced subscription check
        if datetime.utcnow() > datetime.fromisoformat(client['subscription_end']):
            raise HTTPException(
                status_code=400, 
                detail="Client subscription expired. Please renew subscription to add questions."
            )
        
        # Check for duplicate question
        if check_duplicate_question(client_id, question_data["question"]):
            raise HTTPException(
                status_code=400,
                detail="This question already exists for this client. Please use a different question."
            )
        
        # Get current plan limits
        current_plan = client['subscription_plan']
        plan_limits = get_plan_limits(current_plan)
        
        current_questions_allowed = plan_limits["questions_allowed"]
        current_questions_used = client['questions_used']
        
        if current_questions_used >= current_questions_allowed:
            raise HTTPException(
                status_code=400, 
                detail=f"Question limit reached for client's {current_plan} plan. "
                       f"Used {current_questions_used}/{current_questions_allowed} questions."
            )
        
        # Add question
        current_time = datetime.utcnow()
        question_id = db.execute_insert('''
            INSERT INTO questions 
            (client_id, website, question, answer, created_by, created_at, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            client_id,
            client['website'],
            question_data["question"],
            question_data["answer"],
            str(current_user["id"]),
            current_time.isoformat(),
            str(current_user["id"]),
            current_time.isoformat()
        ))
        
        # Update client question count
        db.execute_update(
            "UPDATE clients SET questions_used = questions_used + 1 WHERE id = ?",
            (client_id,)
        )
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "admin_add_question",
            str(current_user["id"]),
            "admin",
            str(client_id),
            f'{{"question_id": "{question_id}"}}',
            current_time.isoformat()
        ))
        
        return {"message": "Question added successfully for client"}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error adding question: {str(e)}")

@app.put("/admin/questions/{question_id}")
async def admin_update_question(question_id: str, question_data: dict, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        question = db.fetch_one("SELECT * FROM questions WHERE id = ?", (question_id,))
        if not question:
            raise HTTPException(status_code=404, detail="Question not found")
        
        # Get client to check current subscription status
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (question['client_id'],))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        # Enhanced subscription check
        if datetime.utcnow() > datetime.fromisoformat(client['subscription_end']):
            raise HTTPException(
                status_code=400, 
                detail="Client subscription expired. Please renew subscription to modify questions."
            )
        
        current_time = datetime.utcnow()
        db.execute_update('''
            UPDATE questions SET 
                question = ?, answer = ?, updated_by = ?, updated_at = ?
            WHERE id = ?
        ''', (
            question_data["question"],
            question_data["answer"],
            str(current_user["id"]),
            current_time.isoformat(),
            question_id
        ))
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "admin_update_question",
            str(current_user["id"]),
            "admin",
            question['client_id'],
            f'{{"question_id": "{question_id}"}}',
            current_time.isoformat()
        ))
        
        return {"message": "Question updated successfully"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error updating question: {str(e)}")

@app.delete("/admin/questions/{question_id}")
async def admin_delete_question(question_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        question = db.fetch_one("SELECT * FROM questions WHERE id = ?", (question_id,))
        if not question:
            raise HTTPException(status_code=404, detail="Question not found")
        
        # Get client to check subscription status
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (question['client_id'],))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        # Enhanced subscription check
        if datetime.utcnow() > datetime.fromisoformat(client['subscription_end']):
            raise HTTPException(
                status_code=400, 
                detail="Client subscription expired. Please renew subscription to delete questions."
            )
        
        # Delete the question
        db.execute_update("DELETE FROM questions WHERE id = ?", (question_id,))
        
        # Update client question count
        db.execute_update(
            "UPDATE clients SET questions_used = questions_used - 1 WHERE id = ?",
            (question['client_id'],)
        )
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "admin_delete_question",
            str(current_user["id"]),
            "admin",
            question['client_id'],
            f'{{"question_id": "{question_id}"}}',
            datetime.utcnow().isoformat()
        ))
        
        return {"message": "Question deleted successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error deleting question: {str(e)}")

# Client can only view questions (no add/edit/delete)
@app.get("/questions")
async def get_questions(current_user: dict = Depends(get_current_user)):
    try:
        if current_user["user_type"] == "admin":
            questions = db.fetch_all("SELECT * FROM questions")
        else:  # client
            questions = db.fetch_all("SELECT * FROM questions WHERE client_id = ?", (current_user["id"],))
        
        return [dict(q) for q in questions]
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching questions: {str(e)}")

# Subscription endpoints
@app.post("/subscription/create-order")
async def create_subscription_order(subscription_data: dict, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "client":
        raise HTTPException(status_code=403, detail="Only clients can create subscriptions")
    
    plan = subscription_data.get("plan")
    website = subscription_data.get("website")
    
    if not website:
        raise HTTPException(status_code=400, detail="Website is required for subscription")
    
    # Verify client owns this website or it's new
    existing_client = db.fetch_one(
        "SELECT id FROM clients WHERE id = ? AND website = ?",
        (current_user["id"], website)
    )
    
    if not existing_client:
        # Check if website already exists for other clients
        website_exists = db.fetch_one("SELECT id FROM clients WHERE website = ?", (website,))
        if website_exists:
            raise HTTPException(status_code=400, detail="Website already registered by another client")
    
    amount_map = {
        "monthly": 299900,  # in paise
        "quarterly": 699900,
        "yearly": 999900
    }
    
    amount = amount_map.get(plan)
    
    if not amount:
        raise HTTPException(status_code=400, detail="Invalid plan")
    
    try:
        order_data = {
            "amount": amount,
            "currency": "INR",
            "receipt": f"subscription_{current_user['id']}_{website}",
            "notes": {
                "plan": plan,
                "client_id": str(current_user["id"]),
                "website": website
            }
        }
        
        order = razorpay_client.order.create(data=order_data)
        return order
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Payment order creation failed: {str(e)}")

# Enhanced subscription verification to update plan limits using centralized function
@app.post("/subscription/verify")
async def verify_subscription(verification_data: dict, current_user: dict = Depends(get_current_user)):
    try:
        params_dict = {
            'razorpay_order_id': verification_data['razorpay_order_id'],
            'razorpay_payment_id': verification_data['razorpay_payment_id'],
            'razorpay_signature': verification_data['razorpay_signature']
        }
        
        # Verify payment signature
        razorpay_client.utility.verify_payment_signature(params_dict)
        
        # Update client subscription using centralized function
        plan = verification_data.get("plan")
        amount_map = {
            "monthly": 299900,
            "quarterly": 699900,
            "yearly": 999900
        }
        
        amount = amount_map.get(plan, 0)
        
        if not plan:
            raise HTTPException(status_code=400, detail="Invalid plan")
        
        # Use centralized function to update subscription
        updated_client = update_client_subscription(
            client_id=str(current_user["id"]),
            new_plan=plan,
            is_new_subscription=True
        )
        
        # Create subscription record
        current_time = datetime.utcnow()
        db.execute_insert('''
            INSERT INTO subscriptions 
            (client_id, plan, amount, razorpay_payment_id, razorpay_order_id, start_date, end_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            str(current_user["id"]),
            plan,
            amount,
            verification_data["razorpay_payment_id"],
            verification_data["razorpay_order_id"],
            updated_client['subscription_start'],
            updated_client['subscription_end'],
            current_time.isoformat()
        ))
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "subscription_created",
            str(current_user["id"]),
            current_user["user_type"],
            str(current_user["id"]),
            f'{{"plan": "{plan}", "amount": {amount}, "payment_id": "{verification_data["razorpay_payment_id"]}"}}',
            current_time.isoformat()
        ))
        
        return {"message": "Subscription activated successfully"}
    
    except razorpay.errors.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Payment verification failed")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Payment verification error: {str(e)}")

# Enhanced endpoint to get client's current subscription status
@app.get("/subscription/status")
async def get_subscription_status(current_user: dict = Depends(get_current_user)):
    try:
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (current_user["id"],))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        current_time = datetime.utcnow()
        subscription_end = datetime.fromisoformat(client['subscription_end']) if client['subscription_end'] else current_time
        is_expired = current_time > subscription_end
        
        # Get current plan limits
        current_plan = client['subscription_plan']
        plan_limits = get_plan_limits(current_plan)
        
        # Use plan limits instead of stored values
        questions_allowed = plan_limits["questions_allowed"]
        questions_used = client['questions_used']
        user_hits_allowed = plan_limits["user_hits_allowed"]
        user_hits_used = client['user_hits_used']
        
        subscription_status = {
            "plan": current_plan,
            "start_date": client['subscription_start'],
            "end_date": subscription_end.isoformat(),
            "questions_allowed": questions_allowed,
            "questions_used": questions_used,
            "questions_remaining": questions_allowed - questions_used,
            "user_hits_allowed": user_hits_allowed,
            "user_hits_used": user_hits_used,
            "user_hits_remaining": user_hits_allowed - user_hits_used,
            "website": client['website'],
            "is_active": client['is_active'],
            "is_trial": current_plan == "trial",
            "is_expired": is_expired,
            "days_remaining": max(0, (subscription_end - current_time).days) if not is_expired else 0
        }
        
        return subscription_status
        
    except Exception as e:
        logger.error(f"Error in subscription status: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error fetching subscription status: {str(e)}")

# Add a new endpoint to sync subscription limits
@app.post("/admin/clients/{client_id}/sync-limits")
async def sync_client_limits(client_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (client_id,))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        current_plan = client['subscription_plan']
        plan_limits = get_plan_limits(current_plan)
        
        # Update client with correct limits
        db.execute_update('''
            UPDATE clients SET 
                questions_allowed = ?, 
                user_hits_allowed = ?
            WHERE id = ?
        ''', (
            plan_limits["questions_allowed"],
            plan_limits["user_hits_allowed"],
            client_id
        ))
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "sync_client_limits",
            str(current_user["id"]),
            "admin",
            client_id,
            f'{{"previous_limits": {{"questions_allowed": {client["questions_allowed"]}, "user_hits_allowed": {client["user_hits_allowed"]}}}, "new_limits": {{"questions_allowed": {plan_limits["questions_allowed"]}, "user_hits_allowed": {plan_limits["user_hits_allowed"]}}}}}',
            datetime.utcnow().isoformat()
        ))
        
        return {
            "message": "Client limits synced successfully",
            "plan": current_plan,
            "new_limits": {
                "questions_allowed": plan_limits["questions_allowed"],
                "user_hits_allowed": plan_limits["user_hits_allowed"]
            }
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error syncing client limits: {str(e)}")

# Add endpoint to get available plans
@app.get("/subscription/plans")
async def get_subscription_plans():
    plans = [
        {
            "id": "monthly",
            "name": "Monthly",
            "price": 2999,
            "price_paise": 299900,
            "questions_allowed": 15,
            "user_hits_allowed": 100,
            "description": "Perfect for small businesses",
            "features": ["15 questions", "100 user hits/month", "Question modifications allowed"]
        },
        {
            "id": "quarterly",
            "name": "Quarterly",
            "price": 6999,
            "price_paise": 699900,
            "questions_allowed": 70,
            "user_hits_allowed": 400,
            "description": "Great value for growing businesses",
            "savings": "Save 22%",
            "features": ["70 questions", "400 user hits/quarter", "Question modifications allowed", "Priority support"]
        },
        {
            "id": "yearly",
            "name": "Yearly",
            "price": 9999,
            "price_paise": 999900,
            "questions_allowed": 150,
            "user_hits_allowed": 1200,
            "description": "Best value for established businesses",
            "savings": "Save 58%",
            "features": ["150 questions", "1200 user hits/year", "Question modifications allowed", "Priority support", "Advanced analytics"]
        }
    ]
    return plans

@app.get("/subscription/payment/{payment_id}")
async def get_payment_details(payment_id: str, current_user: dict = Depends(get_current_user)):
    try:
        payment = razorpay_client.payment.fetch(payment_id)
        return payment
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch payment details: {str(e)}")

# Admin endpoints
@app.get("/admin/clients")
async def get_all_clients(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    clients = db.fetch_all("SELECT * FROM clients")
    return [dict(client) for client in clients]

@app.get("/admin/questions")
async def get_all_questions(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    questions = db.fetch_all("SELECT * FROM questions")
    return [dict(question) for question in questions]

@app.get("/admin/subscriptions")
async def get_all_subscriptions(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    subscriptions = db.fetch_all("SELECT * FROM subscriptions")
    return [dict(subscription) for subscription in subscriptions]

@app.get("/admin/logs")
async def get_system_logs(limit: int = 100, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    logs = db.fetch_all("SELECT * FROM logs ORDER BY timestamp DESC LIMIT ?", (limit,))
    return [dict(log) for log in logs]

@app.delete("/admin/clients/{client_id}")
async def delete_client(client_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    # Delete client and all associated data
    db.execute_update("DELETE FROM clients WHERE id = ?", (client_id,))
    db.execute_update("DELETE FROM questions WHERE client_id = ?", (client_id,))
    db.execute_update("DELETE FROM question_stats WHERE client_id = ?", (client_id,))
    db.execute_update("DELETE FROM question_requests WHERE client_id = ?", (client_id,))
    
    return {"message": "Client and all associated data deleted successfully"}

@app.get("/admin/clients-search")
async def search_clients(query: str = "", current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        if query:
            clients = db.fetch_all('''
                SELECT * FROM clients 
                WHERE name LIKE ? OR email LIKE ? OR website LIKE ? OR mobile LIKE ?
                LIMIT 50
            ''', (f"%{query}%", f"%{query}%", f"%{query}%", f"%{query}%"))
        else:
            clients = db.fetch_all("SELECT * FROM clients LIMIT 50")
        
        return [dict(client) for client in clients]
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error searching clients: {str(e)}")

# Add this function for duplicate question checking
def check_duplicate_question(client_id: str, question: str) -> bool:
    """Check if a question already exists for a client"""
    normalized_question = question.strip().lower()
    
    existing_question = db.fetch_one(
        "SELECT id FROM questions WHERE client_id = ? AND LOWER(question) = ?",
        (client_id, normalized_question)
    )
    
    return existing_question is not None

# Enhanced Admin endpoint to update client subscription manually using centralized function
@app.put("/admin/clients/{client_id}/subscription")
async def admin_update_client_subscription(client_id: str, subscription_data: dict, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        new_plan = subscription_data.get("plan")
        if not new_plan:
            raise HTTPException(status_code=400, detail="Plan is required")
        
        # Use centralized function to update subscription
        updated_client = update_client_subscription(
            client_id=client_id,
            new_plan=new_plan,
            is_new_subscription=True
        )
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "admin_update_subscription",
            str(current_user["id"]),
            "admin",
            client_id,
            f'{{"plan": "{new_plan}", "previous_plan": "{subscription_data.get("previous_plan")}"}}',
            datetime.utcnow().isoformat()
        ))
        
        return {"message": f"Client subscription updated to {new_plan} successfully"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error updating client subscription: {str(e)}")

# Add endpoint to refresh CORS origins (for admin use)
@app.post("/admin/refresh-cors")
async def refresh_cors_origins(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        current_origins = get_cors_origins()
        return {
            "message": "CORS origins refreshed (requires app restart for full effect)",
            "current_origins": current_origins
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error refreshing CORS: {str(e)}")

# Add admin endpoint to get client details
@app.get("/admin/clients/{client_id}")
async def get_client_details(client_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        client = db.fetch_one("SELECT * FROM clients WHERE id = ?", (client_id,))
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        
        # Get questions for this client
        questions = db.fetch_all(
            "SELECT * FROM questions WHERE client_id = ? ORDER BY created_at DESC LIMIT 10",
            (client_id,)
        )
        
        # Get user questions stats
        total_user_questions = db.fetch_one(
            "SELECT COUNT(*) as count FROM question_stats WHERE client_id = ?",
            (client_id,)
        )['count']
        
        valid_user_questions = db.fetch_one(
            "SELECT COUNT(*) as count FROM question_stats WHERE client_id = ? AND question_id IS NOT NULL",
            (client_id,)
        )['count']
        
        requested_user_questions = db.fetch_one(
            "SELECT COUNT(*) as count FROM question_stats WHERE client_id = ? AND question_id IS NULL",
            (client_id,)
        )['count']
        
        # Get subscription history
        subscriptions = db.fetch_all(
            "SELECT * FROM subscriptions WHERE client_id = ? ORDER BY created_at DESC",
            (client_id,)
        )
        
        # Prepare response
        client_details = {
            "client_info": dict(client),
            "question_stats": {
                "total_user_questions": total_user_questions,
                "valid_user_questions": valid_user_questions,
                "requested_user_questions": requested_user_questions
            },
            "questions": [dict(q) for q in questions],
            "subscriptions": [dict(s) for s in subscriptions]
        }
        
        return client_details
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching client details: {str(e)}")

# NEW: Endpoint to sync all client subscriptions
@app.post("/admin/sync-all-subscriptions")
async def sync_all_subscriptions(current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        synced_count = sync_all_clients_subscriptions()
        return {
            "message": f"Successfully synced {synced_count} client subscriptions",
            "synced_count": synced_count
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error syncing all subscriptions: {str(e)}")

# Question Request endpoints
@app.post("/question-requests")
async def create_question_request(request_data: dict, current_user: dict = Depends(get_current_user)):
    if current_user["user_type"] != "client":
        raise HTTPException(status_code=403, detail="Only clients can create question requests")
    
    try:
        current_time = datetime.utcnow()
        
        # Create question request
        request_id = db.execute_insert('''
            INSERT INTO question_requests 
            (client_id, request_type, question, answer, status, created_by, created_by_type, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            str(current_user["id"]),
            request_data["request_type"],
            request_data.get("question"),
            request_data.get("answer"),
            "pending",
            str(current_user["id"]),
            current_user["user_type"],
            current_time.isoformat(),
            current_time.isoformat()
        ))
        
        # Create notification for all admins
        admins = db.fetch_all("SELECT * FROM admins")
        
        client_name = current_user.get("name", "Unknown Client")
        request_type_display = request_data["request_type"].replace("_", " ").title()
        
        for admin in admins:
            db.execute_insert('''
                INSERT INTO notifications 
                (user_id, user_type, title, message, type, data, is_read, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                admin['id'],
                "admin",
                f"New Question Request - {request_type_display}",
                f"Client {client_name} has requested a question {request_data['request_type']}",
                "question_request",
                f'{{"request_id": "{request_id}", "client_id": "{current_user["id"]}", "client_name": "{client_name}", "request_type": "{request_data["request_type"]}", "question": "{request_data.get("question")}", "answer": "{request_data.get("answer")}", "created_by_type": "{current_user["user_type"]}"}}',
                False,
                current_time.isoformat()
            ))
        
        # Create log
        db.execute_insert('''
            INSERT INTO logs (action, user_id, user_type, client_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            "create_question_request",
            str(current_user["id"]),
            current_user["user_type"],
            str(current_user["id"]),
            f'{{"request_id": "{request_id}", "request_type": "{request_data["request_type"]}"}}',
            current_time.isoformat()
        ))
        
        return {"message": "Question request submitted successfully", "request_id": request_id}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating question request: {str(e)}")

@app.get("/question-requests")
async def get_question_requests(current_user: dict = Depends(get_current_user)):
    try:
        if current_user["user_type"] == "admin":
            requests = db.fetch_all("SELECT * FROM question_requests ORDER BY created_at DESC")
        else:
            requests = db.fetch_all(
                "SELECT * FROM question_requests WHERE client_id = ? ORDER BY created_at DESC",
                (current_user["id"],)
            )
        
        return [dict(req) for req in requests]
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching question requests: {str(e)}")

# Notification endpoints
@app.get("/notifications")
async def get_notifications(current_user: dict = Depends(get_current_user)):
    try:
        notifications = db.fetch_all('''
            SELECT * FROM notifications 
            WHERE user_id = ? 
            ORDER BY created_at DESC 
            LIMIT 50
        ''', (current_user["id"],))
        
        return [dict(notification) for notification in notifications]
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching notifications: {str(e)}")

@app.put("/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str, current_user: dict = Depends(get_current_user)):
    try:
        # Verify the notification exists and belongs to the current user
        notification = db.fetch_one(
            "SELECT * FROM notifications WHERE id = ? AND user_id = ?",
            (notification_id, current_user["id"])
        )
        
        if not notification:
            raise HTTPException(status_code=404, detail="Notification not found")
        
        # Update the notification if not already read
        result = db.execute_update(
            "UPDATE notifications SET is_read = 1 WHERE id = ?",
            (notification_id,)
        )
        
        if result == 0:
            return {"message": "Notification was already read"}
        
        return {"message": "Notification marked as read"}
        
    except Exception as e:
        logger.error(f"Error in mark_notification_read: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error marking notification as read: {str(e)}")
        
@app.get("/notifications/unread-count")
async def get_unread_notifications_count(current_user: dict = Depends(get_current_user)):
    try:
        count = db.fetch_one(
            "SELECT COUNT(*) as count FROM notifications WHERE user_id = ? AND is_read = 0",
            (current_user["id"],)
        )['count']
        
        return {"unread_count": count}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error counting unread notifications: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)