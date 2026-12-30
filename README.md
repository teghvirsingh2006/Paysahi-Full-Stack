\# PaySahi — Failed UPI Payment Management \& Recovery Platform



PaySahi is an educational full-stack project designed to simulate UPI payment failures, track transaction lifecycles, and provide a foundation for payment recovery assistance.



\*\*Current progress: Phase 1, Phase 2 and Phase 3 completed.\*\*



> This project currently uses synthetic payment simulation. It does not connect to real UPI infrastructure, banks, NPCI or payment gateways, and does not transfer real money.



\## Project Progress



| Phase | Description | Status |

|---|---|---|

| Phase 1 | Backend foundation, database and authentication | Completed |

| Phase 2 | Transaction engine and lifecycle management | Completed |

| Phase 3 | Synthetic payment simulator and pending resolution | Completed |

| Phase 4 onwards | Further platform development | Upcoming |



\## Technology Stack



\- Python 3.13

\- FastAPI

\- PostgreSQL

\- SQLAlchemy

\- Alembic

\- Pydantic

\- JWT authentication

\- Passlib and bcrypt

\- Pytest

\- Swagger UI



\## Implemented Features



\### Phase 1 — Backend Foundation and Authentication



\- FastAPI application setup.

\- PostgreSQL database connection.

\- SQLAlchemy models and Alembic migrations.

\- User registration and login.

\- Secure password hashing.

\- JWT access-token authentication.

\- Authenticated user profile endpoint.

\- Duplicate email and phone validation.



\### Phase 2 — Transaction Engine



\- Transaction creation and retrieval.

\- Transaction ownership validation.

\- Bank-account validation.

\- Idempotency-key validation and duplicate protection.

\- Generated transaction references.

\- Transaction status lifecycle management.

\- Payment event history.

\- Atomic transaction and event persistence.

\- Invalid transition protection.



Supported transaction lifecycle:



\- INITIATED → PROCESSING

\- PROCESSING → SUCCESS / FAILED / PENDING

\- PENDING → SUCCESS / FAILED

\- SUCCESS → REVERSED



FAILED, REVERSED and CREDITED are terminal states.



\### Phase 3 — Payment Simulation



\- Controlled SUCCESS, FAILED and PENDING outcomes.

\- Random outcome simulation with configurable probabilities.

\- Synthetic response codes:

&#x20; - SIM-000: SUCCESS

&#x20; - SIM-001 / SIM-002 / SIM-003: FAILED

&#x20; - SIM-102: PENDING

\- Synthetic response delay metadata.

\- Payment processing service.

\- Pending payment resolution.

\- Authenticated payment simulation endpoints.

\- Transaction ownership and repeat-processing protection.

\- Atomic persistence and rollback handling.

\- Detailed payment event history.



All simulation response codes are fictional and are not official UPI or bank response codes.



\## API Endpoints



\### Authentication



| Method | Endpoint | Purpose |

|---|---|---|

| POST | `/auth/register` | Register a user |

| POST | `/auth/login` | Authenticate and obtain JWT |

| GET | `/auth/me` | Retrieve authenticated profile |



\### Transactions



| Method | Endpoint | Purpose |

|---|---|---|

| POST | `/transactions` | Create transaction |

| GET | `/transactions` | List transactions |

| GET | `/transactions/{transaction\_id}` | Retrieve transaction |

| GET | `/transactions/{transaction\_id}/events` | Retrieve event history |

| PATCH | `/transactions/{transaction\_id}/status` | Update transaction status |



\### Payment Simulation



| Method | Endpoint | Purpose |

|---|---|---|

| POST | `/transactions/{transaction\_id}/simulate` | Run payment simulation |

| POST | `/transactions/{transaction\_id}/resolve` | Resolve pending payment |



Protected endpoints require a valid Bearer JWT access token.



\## Local Setup



\### 1. Clone the repository



```bash

git clone https://github.com/teghvirsingh2006/Paysahi-Full-Stack.git

cd Paysahi-Full-Stack

```



\### 2. Create and activate virtual environment



Windows PowerShell:



```powershell

cd backend

python -m venv venv

.\\venv\\Scripts\\Activate.ps1

```



\### 3. Install dependencies



```powershell

python -m pip install -r requirements.txt

```



\### 4. Configure environment variables



Create a `.env` file inside `backend/` using the project's configuration requirements.



Configure the PostgreSQL connection, JWT secret, algorithm and token expiration settings.



Never commit `.env` or real credentials.



\### 5. Apply database migrations



```powershell

alembic upgrade head

```



\### 6. Start the API server



```powershell

uvicorn app.main:app --reload

```



\### 7. Open API documentation



Swagger UI:



http://127.0.0.1:8000/docs



Health check:



http://127.0.0.1:8000/health



\## Testing



Run the complete automated test suite from the backend directory:



```powershell

python -m pytest -v

```



\*\*Phase 3 verification:\*\*



\- 101 automated tests passed.

\- SUCCESS simulation manually verified.

\- FAILED simulation manually verified.

\- PENDING simulation manually verified.

\- PENDING → SUCCESS manually verified.

\- PENDING → FAILED manually verified.

\- Payment event histories verified through Swagger.



One existing Starlette/httpx deprecation warning was reported during testing.



\## Project Structure



```text

PaySahi/

├── backend/

│   ├── app/

│   │   ├── api/

│   │   ├── core/

│   │   ├── database/

│   │   ├── models/

│   │   ├── schemas/

│   │   ├── services/

│   │   └── main.py

│   ├── migrations/

│   ├── tests/

│   ├── requirements.txt

│   └── alembic.ini

├── .gitignore

└── README.md

```



\## Important Disclaimer



PaySahi is currently an educational software project. Payment outcomes, bank references and response codes are synthetic. No real payments, refunds or bank transactions are performed.



\## Development Status



\*\*Completed through Phase 3.\*\*



Further development will extend the platform with additional failed-payment recovery capabilities and the remaining planned full-stack features.
