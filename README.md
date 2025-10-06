MessageHub

FastAPI aplikacija za kesiranje poruka s Redis i JWT autentifikacijom.

Sta radi:
- Registracija i prijava korisnika
- Slanje i primanje poruka
- Redis kesiranje za performanse
- JWT sigurnost

Pokretanje:
1. pip install -r requirements.txt
2. cp .env.example .env (urediti environment varijable)
3. python main.py

Pristup:
- API: http://localhost:8000
- Dokumentacija: http://localhost:8000/docs

Redis demo endpointi:
- GET /redis/status
- GET /redis/demo
- DELETE /redis/clear

Tehnologije: FastAPI, SQLAlchemy, Redis, JWT, SQLite