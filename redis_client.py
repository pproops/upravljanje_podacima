import redis
import json
from typing import Optional, Any
import logging

logger = logging.getLogger(__name__)

class RedisClient:
    def __init__(self, host: str = 'localhost', port: int = 6379, db: int = 0):
        try:
            self.redis_client = redis.Redis(
                host=host, 
                port=port, 
                db=db, 
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5
            )
            # Test connection
            self.redis_client.ping()
            self.connected = True
            logger.info("Redis connected successfully")
        except (redis.ConnectionError, redis.TimeoutError) as e:
            logger.warning(f"Redis connection failed: {e}. Running without cache.")
            self.connected = False
    
    def get(self, key: str) -> Optional[Any]:
        if not self.connected:
            return None
        try:
            value = self.redis_client.get(key)
            return json.loads(value) if value else None
        except Exception as e:
            logger.error(f"Redis GET error for key {key}: {e}")
            return None
    
    def set(self, key: str, value: Any, expire: int = 300) -> bool:
        if not self.connected:
            return False
        try:
            return self.redis_client.set(key, json.dumps(value), ex=expire)
        except Exception as e:
            logger.error(f"Redis SET error for key {key}: {e}")
            return False
    
    def delete(self, *keys: str) -> int:
        if not self.connected:
            return 0
        try:
            return self.redis_client.delete(*keys)
        except Exception as e:
            logger.error(f"Redis DELETE error for keys {keys}: {e}")
            return 0
    
    def clear_all(self) -> bool:
        if not self.connected:
            return False
        try:
            self.redis_client.flushdb()
            return True
        except Exception as e:
            logger.error(f"Redis CLEAR error: {e}")
            return False

class MemoryCache:
    def __init__(self):
        self.cache = {}
        self.connected = True
        
    def get(self, key: str):
        return self.cache.get(key)
    
    def set(self, key: str, value: Any, expire: int = 300):
        self.cache[key] = value
        return True
        
    def delete(self, *keys: str):
        for key in keys:
            self.cache.pop(key, None)
        return len(keys)
    
    def clear_all(self):
        self.cache.clear()
        return True

try:
    redis_client = RedisClient()
    if not redis_client.connected:
        logger.info("Redis not available, using memory cache fallback")
        redis_client = MemoryCache()
except Exception:
    logger.info("Using memory cache fallback")
    redis_client = MemoryCache()