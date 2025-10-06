from fastapi import FastAPI, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from passlib.context import CryptContext
from jose import JWTError, jwt
from datetime import datetime, timedelta
from typing import Optional, List
import uvicorn
import logging
import os
from dotenv import load_dotenv

from database import get_db, engine
from models import User, Message, Base
from schemas import (
    UserCreate, UserResponse, UserLogin, 
    MessageCreate, MessageResponse, ChatMessage, 
    RecentMessagesResponse
)
from redis_client import redis_client

load_dotenv()

Base.metadata.create_all(bind=engine)

SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")
ALGORITHM = os.getenv("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))

import hashlib

security = HTTPBearer()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="MessageHub", 
    description="Napredni backend za keširanje poruka s Redis i autentifikacijom",
    version="2.0.0"
)

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode('utf-8')).hexdigest()

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return hash_password(plain_password) == hashed_password

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security), db: Session = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise credentials_exception
    return user

@app.get("/")
async def root():
    return {
        "message": "MessageHub - Enhanced Backend pokrenut!", 
        "status": "OK",
        "version": "2.0.0",
        "features": ["SQLite Database", "Redis Cache", "JWT Authentication"]
    }

@app.post("/register", response_model=UserResponse)
async def register_user(user: UserCreate, db: Session = Depends(get_db)):
    """Registriraj novog korisnika"""
    existing_user = db.query(User).filter(
        (User.username == user.username) | (User.email == user.email)
    ).first()
    
    if existing_user:
        raise HTTPException(
            status_code=400, 
            detail="Korisnik s tim korisničkim imenom ili emailom već postoji"
        )
    hashed_pwd = hash_password(user.password)
    db_user = User(
        username=user.username,
        email=user.email,
        hashed_password=hashed_pwd
    )
    
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    
    
    redis_client.delete("users")
    
    logger.info(f"Novi korisnik registriran: {user.username}")
    return db_user

@app.post("/login")
async def login_user(user_login: UserLogin, db: Session = Depends(get_db)):
    """Prijavi korisnika i vrati JWT token"""
    db_user = db.query(User).filter(User.username == user_login.username).first()
    
    if not db_user or not verify_password(user_login.password, db_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Neispravno korisničko ime ili lozinka"
        )
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": db_user.username}, expires_delta=access_token_expires
    )
    
    return {
        "access_token": access_token, 
        "token_type": "bearer",
        "user": {
            "id": db_user.id,
            "username": db_user.username,
            "email": db_user.email
        }
    }

@app.get("/users/", response_model=List[UserResponse])
async def get_all_users(
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Dohvati sve korisnike (autentificirani endpoint)"""

    cached_users = redis_client.get("users")
    if cached_users:
        logger.info("Dohvaćanje korisnika iz Redis keša")
        return cached_users
    
    
    users = db.query(User).all()
    users_data = [{"id": u.id, "username": u.username, "email": u.email, "created_at": u.created_at} for u in users]
    
    redis_client.set("users", users_data, expire=600)
    
    logger.info(f"Dohvaćeno {len(users)} korisnika iz baze")
    return users

@app.get("/users/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int, 
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Dohvati korisnika po ID-u"""
    user = db.query(User).filter(User.id == user_id).first()
    
    if not user:
        raise HTTPException(status_code=404, detail="Korisnik nije pronađen")
    
    return user

@app.post("/messages/", response_model=MessageResponse)
async def send_message(
    message: ChatMessage, 
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Pošalji poruku (autentificirani korisnik)"""
    
    db_message = Message(
        content=message.content,
        sender_id=current_user.id
    )
    
    db.add(db_message)
    db.commit()
    db.refresh(db_message)
    
    
    redis_client.delete("messages:recent", "messages:all")
    
    logger.info(f"Nova poruka od {current_user.username}: {message.content[:50]}...")
    return db_message

@app.get("/messages/recent", response_model=RecentMessagesResponse)
async def get_recent_messages(
    limit: int = 20,
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Dohvati najnovije poruke"""
    cache_key = f"messages:recent:{limit}"
    
   
    cached_messages = redis_client.get(cache_key)
    if cached_messages:
        logger.info("Dohvaćanje najnovijih poruka iz Redis keša")
        return RecentMessagesResponse(
            messages=cached_messages, 
            count=len(cached_messages), 
            source="cache"
        )
    
    
    messages = db.query(Message).join(User).order_by(Message.created_at.desc()).limit(limit).all()
    
    
    messages_data = [
        {
            "id": msg.id,
            "content": msg.content,
            "sender_id": msg.sender_id,
            "created_at": msg.created_at,
            "sender": {
                "id": msg.sender.id,
                "username": msg.sender.username,
                "email": msg.sender.email,
                "created_at": msg.sender.created_at
            }
        } for msg in messages
    ]
    
    redis_client.set(cache_key, messages_data, expire=300)  
    
    logger.info(f"Dohvaćeno {len(messages)} najnovijih poruka iz baze")
    return RecentMessagesResponse(
        messages=messages, 
        count=len(messages), 
        source="database"
    )

@app.get("/messages/user/{user_id}")
async def get_user_messages(
    user_id: int, 
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Dohvati poruke određenog korisnika"""
   
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Korisnik ne postoji")
    
    
    messages = db.query(Message).filter(Message.sender_id == user_id).order_by(Message.created_at.desc()).all()
    
    return {
        "messages": messages, 
        "count": len(messages), 
        "user": {"id": user.id, "username": user.username},
        "source": "database"
    }

@app.get("/messages/", response_model=List[MessageResponse])
async def get_all_messages(
    limit: int = 100,
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Dohvati sve poruke"""
    cache_key = f"messages:all:{limit}"
    
    
    cached_messages = redis_client.get(cache_key)
    if cached_messages:
        return cached_messages
    
    
    messages = db.query(Message).join(User).order_by(Message.created_at.desc()).limit(limit).all()
    
    
    redis_client.set(cache_key, [msg for msg in messages], expire=600)
    
    return messages

@app.get("/stats")
async def get_stats(
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Statistike aplikacije"""
    total_users = db.query(User).count()
    total_messages = db.query(Message).count()
    
    
    last_message = db.query(Message).order_by(Message.created_at.desc()).first()
    
    return {
        "total_users": total_users,
        "total_messages": total_messages,
        "last_message": {
            "id": last_message.id,
            "content": last_message.content[:50] + "..." if len(last_message.content) > 50 else last_message.content,
            "sender": last_message.sender.username,
            "created_at": last_message.created_at
        } if last_message else None,
        "app_status": "running - enhanced",
        "redis_connected": redis_client.connected
    }

@app.delete("/reset")
async def reset_data(
    current_user: User = Depends(get_current_user), 
    db: Session = Depends(get_db)
):
    """Resetiraj sve podatke (za testiranje) - OPREZ!"""
    
    db.query(Message).delete()
    
    db.query(User).filter(User.id != current_user.id).delete()
    
    db.commit()
    
    
    redis_client.clear_all()
    logger.warning(f"Podaci resetirani od strane korisnika: {current_user.username}")
    return {"message": "Svi podaci resetirani (osim vašeg korisničkog računa)"}


@app.get("/me", response_model=UserResponse)
async def get_current_user_info(current_user: User = Depends(get_current_user)):
    """Dohvati informacije o trenutno prijavljenom korisniku"""
    return current_user

@app.delete("/messages/{message_id}")
async def delete_message(
    message_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Obriši svoju poruku"""
    message = db.query(Message).filter(Message.id == message_id).first()
    
    if not message:
        raise HTTPException(status_code=404, detail="Poruka nije pronađena")
    
    
    if message.sender_id != current_user.id:
        raise HTTPException(
            status_code=403, 
            detail="Možete obrisati samo svoje poruke"
        )
    
    db.delete(message)
    db.commit()
    
    
    redis_client.delete("messages:recent:20", "messages:all:100")
    
    return {"message": "Poruka obrisana"}

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow(),
        "database": "connected",
        "redis": "connected" if redis_client.connected else "disconnected"
    }

@app.get("/debug/users")
async def debug_users(db: Session = Depends(get_db)):
    """Debug endpoint - prikaži sve korisnike (bez lozinki)"""
    users = db.query(User).all()
    return {
        "total_users": len(users),
        "users": [
            {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "created_at": user.created_at
            } for user in users
        ]
    }

@app.get("/redis/status")
async def redis_status():
    """Provjeri Redis status i prikaži cache informacije"""
    return {
        "redis_connected": redis_client.connected if hasattr(redis_client, 'connected') else True,
        "cache_type": "Redis" if hasattr(redis_client, 'redis_client') else "Memory Cache",
        "message": "Redis cache is operational" if redis_client.connected else "Using fallback memory cache",
        "cache_keys_example": ["users", "messages:recent:20", "messages:all:100"]
    }

@app.get("/redis/demo")
async def redis_demo(db: Session = Depends(get_db)):
    """Demo Redis cache funkcionalnosti"""
    import time
    
    cache_key = "demo:performance_test"
    
    
    start_time = time.time()
    cached_data = redis_client.get(cache_key)
    if not cached_data:
        
        users_count = db.query(User).count()
        messages_count = db.query(Message).count()
        
        demo_data = {
            "users": users_count,
            "messages": messages_count,
            "timestamp": datetime.utcnow().isoformat(),
            "source": "database"
        }
        
        
        redis_client.set(cache_key, demo_data, expire=60)
        cache_status = "CACHE MISS - Data loaded from database"
    else:
        demo_data = cached_data
        demo_data["source"] = "cache"
        cache_status = "CACHE HIT - Data loaded from Redis cache"
    
    query_time = round((time.time() - start_time) * 1000, 2)
    
    return {
        "cache_demo": "Redis Performance Test",
        "status": cache_status,
        "query_time_ms": query_time,
        "data": demo_data,
        "cache_benefits": {
            "first_request": "Slower (database query + cache storage)",
            "subsequent_requests": "Much faster (direct cache retrieval)",
            "performance_improvement": "Up to 10x faster response times"
        }
    }

@app.delete("/redis/clear")
async def clear_redis_cache(current_user: User = Depends(get_current_user)):
    """Obriši Redis cache"""
    if hasattr(redis_client, 'clear_all'):
        redis_client.clear_all()
    else:
        redis_client.delete("users", "messages:recent:20", "messages:all:100", "demo:performance_test")
    
    return {
        "message": "Redis cache cleared successfully",
        "cleared_by": current_user.username,
        "note": "Next requests will be slower (cache miss)"
    }

if __name__ == "__main__":
    uvicorn.run(
        app, 
        host="0.0.0.0", 
        port=8000,
        log_level="info"
    )
