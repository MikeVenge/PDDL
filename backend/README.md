# PDDL RLHF Backend

FastAPI backend for the PDDL RLHF system.

## Local Development

1. **Install dependencies:**
```bash
pip install -r requirements.txt
```

2. **Set up environment variables:**
```bash
# Copy the example file
cp ../.env.example .env

# Edit .env with your configuration:
# - ALLOWED_ORIGINS: Set to http://localhost:5173 for local development
# - GOOGLE_CLOUD_PROJECT: Your Google Cloud project ID
# - GOOGLE_CLOUD_LOCATION: Your Google Cloud region (e.g., us-central1)
# - PDDL_MODEL: Your Vertex AI model ID
# - GOOGLE_APPLICATION_CREDENTIALS_JSON: Service account credentials (for production)
```

3. **Run the server:**
```bash
python main.py
# or
uvicorn main:app --reload --port 8000
```

4. **Test the API:**
```bash
curl http://localhost:8000/
```

## API Endpoints

### `GET /`
Health check endpoint.

### `POST /api/generate-plan`
Generate a PDDL plan from a prompt.

**Request:**
```json
{
  "prompt": "Your planning problem...",
  "temperature": 0.5,
  "max_tokens": 10000
}
```

**Response:**
```json
{
  "session_id": "uuid",
  "prompt": "...",
  "plan_text": "...",
  "steps": [...],
  "metadata": {...}
}
```

### `POST /api/submit-feedback`
Submit human feedback and generate training dataset.

**Request:**
```json
{
  "session_id": "uuid",
  "prompt": "...",
  "plan_text": "...",
  "feedback": [...],
  "metadata": {...}
}
```

**Response:**
```json
{
  "success": true,
  "dataset": {...},
  "file_path": "..."
}
```

### `GET /api/export-dataset/{session_id}?format=json`
Export a specific dataset.

## Deployment to Railway

1. Create a new project on Railway
2. Connect your GitHub repository
3. Set the root directory to `/backend`
4. Add environment variables:
   - `GOOGLE_CLOUD_PROJECT`: Your Google Cloud project ID
   - `GOOGLE_CLOUD_LOCATION`: Your Google Cloud region (e.g., us-central1)
   - `PDDL_MODEL`: Your Vertex AI model ID
   - `GOOGLE_APPLICATION_CREDENTIALS_JSON`: Your service account JSON (as string)
   - `ALLOWED_ORIGINS`: Comma-separated list of allowed origins (e.g., `http://localhost:5173,https://your-app.vercel.app`)
5. Deploy!

Railway will automatically:
- Detect Python and install dependencies
- Set the `PORT` environment variable
- Run the start command from `railway.json`

## Environment Variables

### Required
- `GOOGLE_CLOUD_PROJECT`: Your Google Cloud project ID
- `GOOGLE_CLOUD_LOCATION`: Google Cloud region (default: us-central1)
- `PDDL_MODEL`: Vertex AI model ID
- `GOOGLE_APPLICATION_CREDENTIALS_JSON`: Service account credentials as JSON string (for production)

### Optional
- `ALLOWED_ORIGINS`: Comma-separated list of allowed CORS origins (default: `http://localhost:5173`)
- `PORT`: Server port (default: 8000, Railway sets this automatically)

### CORS Configuration

The backend uses environment-based CORS configuration for security:
- **Local Development**: Defaults to `http://localhost:5173` (Vite dev server)
- **Production**: Set `ALLOWED_ORIGINS` to your Vercel frontend URL
- **Multiple Origins**: Use comma-separated values (e.g., `http://localhost:5173,https://your-app.vercel.app`)

**Security Note:** Never use wildcard `*` in production. Always specify exact allowed origins.

## Directory Structure

```
backend/
├── main.py              # FastAPI application
├── requirements.txt     # Python dependencies
├── railway.json         # Railway deployment config
├── training_data/       # Stored feedback sessions
└── README.md           # This file

../.env.example          # Example environment variables (in project root)
```

