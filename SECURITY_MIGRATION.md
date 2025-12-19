# 🔒 Security Migration Guide - API Key Remediation

## ⚠️ CRITICAL: Immediate Actions Required

This document outlines the **mandatory steps** to complete the security remediation after removing hardcoded API keys from the codebase.

---

## 🚨 Phase 1: IMMEDIATE - Revoke Exposed API Keys

### Exposed API Keys (MUST BE REVOKED IMMEDIATELY)

The following Fireworks AI API keys were exposed in the git repository and **MUST** be revoked:

1. `fw_3ZNkrZnbfKVHhU65bFirkpJr` (found in `pddl_planner.py`)
2. `fw_3ZHFp8ZR5WeoadXcFcjEKY4z` (found in multiple documentation files)

### Steps to Revoke Keys

1. **Log in to Fireworks AI Dashboard:**
   - Visit: https://fireworks.ai/
   - Navigate to API Keys section

2. **Revoke Each Exposed Key:**
   - Find each key listed above
   - Click "Revoke" or "Delete"
   - Confirm revocation

3. **Verify Revocation:**
   - Test that the old keys no longer work:
   ```bash
   curl -X POST https://api.fireworks.ai/inference/v1/chat/completions \
     -H "Authorization: Bearer fw_3ZHFp8ZR5WeoadXcFcjEKY4z" \
     -H "Content-Type: application/json" \
     -d '{"model": "test", "messages": [{"role": "user", "content": "test"}]}'
   ```
   - Expected: Authentication error (401 Unauthorized)

---

## 🔑 Phase 2: Generate New API Keys

### Create New Keys with Proper Scoping

1. **Generate New Fireworks AI Key:**
   - In Fireworks AI Dashboard, create a new API key
   - Apply principle of least privilege (minimal required permissions)
   - Add descriptive name: `PDDL-RLHF-Production-YYYY-MM-DD`
   - Document key creation date and purpose

2. **Store Keys Securely:**
   - **DO NOT** commit to git
   - Use environment variables
   - For production: Use Railway/Vercel environment variable settings
   - For local development: Use `.env` file (already in `.gitignore`)

3. **Set Environment Variables:**

   **Local Development (.env file):**
   ```bash
   # Create .env file in project root (backend folder for backend)
   echo "FIREWORKS_API_KEY=your_new_api_key_here" > backend/.env
   ```

   **Railway (Production Backend):**
   ```
   1. Go to Railway Dashboard
   2. Select your project
   3. Click "Variables" tab
   4. Add/Update: FIREWORKS_API_KEY=your_new_api_key_here
   5. Save (triggers auto-redeploy)
   ```

   **Vercel (Production Frontend - if needed):**
   ```
   1. Go to Vercel Dashboard
   2. Select your project
   3. Settings → Environment Variables
   4. Add any required API keys
   5. Redeploy
   ```

---

## 🧹 Phase 3: Git History Scrubbing

### ⚠️ WARNING: History Rewriting Operation

Git history scrubbing **rewrites repository history** and requires all team members to re-clone the repository.

### Prerequisites

- Backup repository before proceeding
- Notify all team members
- Schedule during low-activity period
- Ensure you have force-push permissions

### Option A: Using git-filter-repo (Recommended)

1. **Install git-filter-repo:**
   ```bash
   # macOS
   brew install git-filter-repo
   
   # Ubuntu/Debian
   apt-get install git-filter-repo
   
   # pip
   pip install git-filter-repo
   ```

2. **Create Fresh Clone:**
   ```bash
   # Work on a fresh clone to avoid issues
   git clone https://github.com/your-username/your-repo.git repo-cleanup
   cd repo-cleanup
   ```

3. **Create Pattern File:**
   ```bash
   cat > api-keys.txt << 'EOF'
   fw_3ZNkrZnbfKVHhU65bFirkpJr
   fw_3ZHFp8ZR5WeoadXcFcjEKY4z
   EOF
   ```

4. **Run git-filter-repo:**
   ```bash
   git filter-repo --replace-text api-keys.txt --force
   ```

5. **Verify Scrubbing:**
   ```bash
   # Search all history for the old keys
   git log --all -S "fw_3ZNkrZnbfKVHhU65bFirkpJr"
   git log --all -S "fw_3ZHFp8ZR5WeoadXcFcjEKY4z"
   # Should return no results
   ```

6. **Force Push to Remote:**
   ```bash
   git remote add origin https://github.com/your-username/your-repo.git
   git push origin --force --all
   git push origin --force --tags
   ```

### Option B: Using BFG Repo-Cleaner (Alternative)

1. **Download BFG:**
   ```bash
   # Download from: https://rtyley.github.io/bfg-repo-cleaner/
   # Or use homebrew
   brew install bfg
   ```

2. **Create Fresh Mirror Clone:**
   ```bash
   git clone --mirror https://github.com/your-username/your-repo.git
   cd your-repo.git
   ```

3. **Create Replacement File:**
   ```bash
   cat > replacements.txt << 'EOF'
   fw_3ZNkrZnbfKVHhU65bFirkpJr==>REDACTED_API_KEY
   fw_3ZHFp8ZR5WeoadXcFcjEKY4z==>REDACTED_API_KEY
   EOF
   ```

4. **Run BFG:**
   ```bash
   bfg --replace-text replacements.txt
   ```

5. **Clean and Push:**
   ```bash
   git reflog expire --expire=now --all
   git gc --prune=now --aggressive
   git push --force
   ```

---

## 📋 Phase 4: Post-Migration Verification

### Verification Checklist

- [ ] **Old API keys revoked and non-functional**
  ```bash
  # Test should fail with 401
  curl -H "Authorization: Bearer fw_3ZHFp8ZR5WeoadXcFcjEKY4z" \
    https://api.fireworks.ai/inference/v1/chat/completions
  ```

- [ ] **No hardcoded keys in current codebase**
  ```bash
  # Search for API key patterns
  grep -r "fw_[a-zA-Z0-9]" . --exclude-dir=.git --exclude-dir=node_modules
  # Should only return placeholders or this document
  ```

- [ ] **Git history clean**
  ```bash
  # Search entire history
  git log --all -S "fw_3ZNkrZnbfKVHhU65bFirkpJr"
  git log --all -S "fw_3ZHFp8ZR5WeoadXcFcjEKY4z"
  # Should return no results
  ```

- [ ] **New API keys configured in environments**
  - Railway: Variables tab shows FIREWORKS_API_KEY (value hidden)
  - Local: `.env` file exists with new key (not committed)
  
- [ ] **Application functional with new keys**
  ```bash
  # Test local backend
  cd backend
  python main.py
  # Should start without errors
  
  # Test API call
  curl -X POST http://localhost:8000/api/generate-plan \
    -H "Content-Type: application/json" \
    -d '{"prompt": "test", "temperature": 0.5, "max_tokens": 100}'
  # Should return valid response
  ```

- [ ] **.gitignore properly configured**
  ```bash
  # Verify .gitignore includes credential patterns
  cat .gitignore | grep -E "(\.env|secret|credential|\.key)"
  ```

---

## 👥 Phase 5: Team Communication

### Required Team Actions

**All team members MUST:**

1. **Delete their local repository:**
   ```bash
   cd ..
   rm -rf your-repo
   ```

2. **Re-clone from scratch:**
   ```bash
   git clone https://github.com/your-username/your-repo.git
   cd your-repo
   ```

3. **Set up new API keys:**
   ```bash
   # Backend
   cd backend
   cp .env.example .env  # If exists
   # Edit .env and add new FIREWORKS_API_KEY
   ```

4. **Verify setup:**
   ```bash
   # Test that application works with new keys
   cd backend
   python main.py
   ```

### Communication Template

```
🔒 SECURITY UPDATE - ACTION REQUIRED

We have removed exposed API keys from our repository and cleaned the git history.

REQUIRED ACTIONS (URGENT):
1. Delete your local repository clone
2. Re-clone from GitHub: git clone <repo-url>
3. Request new API keys from [team lead/security contact]
4. Set up .env file with new keys (see SECURITY_MIGRATION.md)
5. DO NOT use old API keys - they have been revoked

DEADLINE: [Set appropriate deadline]

If you have questions, contact [security contact]
```

---

## 🔄 Phase 6: Ongoing Security Practices

### Prevention Measures

1. **Pre-commit Hooks:**
   ```bash
   # Install git-secrets
   git secrets --install
   git secrets --register-aws
   
   # Add custom patterns
   git secrets --add 'fw_[a-zA-Z0-9]{20,}'
   git secrets --add 'FIREWORKS_API_KEY=[^\\s]+'
   ```

2. **Regular Audits:**
   - Weekly: Scan codebase for hardcoded secrets
   - Monthly: Rotate API keys
   - Quarterly: Review access permissions

3. **Secret Scanning:**
   - Enable GitHub secret scanning (if using GitHub)
   - Use tools like `truffleHog` or `detect-secrets`

4. **Documentation:**
   - Keep this document updated
   - Document all API key rotations
   - Maintain audit trail

---

## 📞 Support & Resources

### Tools
- **git-filter-repo**: https://github.com/newren/git-filter-repo
- **BFG Repo-Cleaner**: https://rtyley.github.io/bfg-repo-cleaner/
- **git-secrets**: https://github.com/awslabs/git-secrets
- **truffleHog**: https://github.com/trufflesecurity/truffleHog

### Fireworks AI
- **Dashboard**: https://fireworks.ai/
- **API Documentation**: https://docs.fireworks.ai/
- **Support**: support@fireworks.ai

### Emergency Contact
- For security incidents: [Add security contact]
- For technical issues: [Add technical contact]

---

## ✅ Completion Checklist

Mark each item as you complete it:

- [ ] Phase 1: Revoked all exposed API keys
- [ ] Phase 2: Generated and configured new API keys
- [ ] Phase 3: Scrubbed git history using git-filter-repo or BFG
- [ ] Phase 4: Verified all checks pass
- [ ] Phase 5: Notified team and coordinated re-cloning
- [ ] Phase 6: Implemented prevention measures

**Date Completed:** _______________

**Completed By:** _______________

**Verified By:** _______________

---

## 📝 Audit Log

Document all key-related actions:

| Date | Action | Performed By | Notes |
|------|--------|--------------|-------|
| YYYY-MM-DD | Keys exposed in git | - | Initial discovery |
| YYYY-MM-DD | Hardcoded keys removed | - | Code changes committed |
| | Old keys revoked | | Awaiting action |
| | New keys generated | | Awaiting action |
| | Git history scrubbed | | Awaiting action |
| | Team notified | | Awaiting action |

---

**Last Updated:** [Current Date]
**Document Version:** 1.0
