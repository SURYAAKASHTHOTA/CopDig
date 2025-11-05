# CopDig - Patient Attachment Download Automation

This project automates the process of downloading patient attachments from the DinaCare application using Playwright. It logs in, navigates to patient requests (like "Request for Home Health"), opens each request, and downloads all attachments/PDFs.

## Features

- ✅ Automatic login with credentials from `.env` file
- ✅ Navigation to patient requests/referrals section
- ✅ Opens each patient request (e.g., "Request for Home Health")
- ✅ Downloads all attachments/PDFs for each patient
- ✅ Organizes downloads by patient in separate folders
- ✅ Progress tracking with `progress.json` (resume capability)
- ✅ Retry logic for failed downloads
- ✅ Comprehensive logging to console and `automation.log`
- ✅ Skips already processed patients on subsequent runs

## Setup

1. **Create and activate a virtual environment:**
   ```bash
   # Create virtual environment (using Python 3.11 for compatibility)
   python3.11 -m venv venv
   # If Python 3.11 is not available, try: python3.12 -m venv venv
   
   # Activate virtual environment
   # On macOS/Linux:
   source venv/bin/activate
   # On Windows:
   # venv\Scripts\activate
   ```

2. **Install Python dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Install Playwright browsers:**
   ```bash
   playwright install chromium
   ```

4. **Configure credentials:**
   
   Create a `.env` file in the project root:
   ```bash
   cp .env.example .env
   ```
   
   Then edit `.env` with your credentials:
   ```
   EMAIL=jdelrio@icarehha.com
   PASSWORD=Gfmdc062589*
   DOWNLOAD_DIR=downloads
   ```

## Usage

### Run the automation script:
```bash
python patient_attachment_downloader.py
```

### What the script does:
1. Opens the DinaCare login page in a visible browser
2. Automatically logs in with credentials from `.env`
3. Navigates to the patient requests/referrals section
4. For each patient request:
   - Clicks on the request (e.g., "Request for Home Health")
   - Opens the patient record
   - Finds and downloads all attachments/PDFs
   - Saves them in `downloads/<patient_name>/`
   - Tracks progress in `progress.json`
5. Skips already processed patients on subsequent runs
6. Retries failed downloads up to 3 times

## Configuration

### Change Download Location

Edit the `.env` file:
```
DOWNLOAD_DIR=/path/to/your/downloads
```

Or edit the script directly:
```python
DOWNLOAD_DIR = os.getenv("DOWNLOAD_DIR", "downloads")
```

### Resume Downloads Later

The script automatically tracks progress in `progress.json`. Simply run the script again:
```bash
python patient_attachment_downloader.py
```

It will automatically skip already processed patients and continue from where it left off.

### Manual Progress Management

The `progress.json` file contains:
- `processed_patients`: List of patient IDs that have been successfully processed
- `failed_patients`: List of patients that failed with error details

To reset progress, delete `progress.json`:
```bash
rm progress.json
```

## Output Structure

```
downloads/
├── ANDREA_EURESTI/
│   ├── attachment_1.pdf
│   ├── attachment_2.pdf
│   └── document.pdf
├── JOHN_DOE/
│   └── request_attachment.pdf
└── ...
```

## Logging

The script logs to both:
- **Console**: Real-time progress and status updates
- **File**: `automation.log` - Complete log history

Log messages include:
- ✓ Login success
- ✓ Which patient's attachments were downloaded
- ⚠ If a patient had no attachments
- ✗ If any downloads failed
- ⏭ If a patient was skipped (already processed)

## Troubleshooting

### Login Fails
- Check credentials in `.env` file
- Check `login_failure.png` screenshot (if generated)
- Verify the login page structure hasn't changed

### No Patient Requests Found
- The script uses multiple selector strategies to find requests
- Check the browser window to see what's on the page
- You may need to adjust selectors in `get_patient_requests()` function

### Attachments Not Downloading
- Check if the attachment buttons/links are visible
- The script tries multiple download selector strategies
- Check browser console for JavaScript errors
- Verify download permissions are set correctly

### Browser Closes Immediately
- Make sure Playwright browsers are installed: `playwright install chromium`
- Check Python version compatibility (use Python 3.11 or 3.12)

## Playwright Selectors Used

The script uses these selectors (you can verify them before running):

### Login Page:
- Email: `input[type="email"]`, `input[name*="email"]`, `input[id*="email"]`
- Password: `input[type="password"]`
- Login Button: `button[type="submit"]`, `button:has-text("Login")`, `form button`

### Patient Requests Navigation:
- Request Links: `a:has-text("Requests")`, `a:has-text("Referrals")`, `[href*="request" i]`

### Patient Request Items:
- Request Rows: `tr[class*="request"]`, `.request-row`, `[data-request-id]`

### Download Buttons/Links:
- Download: `button:has-text("Download")`, `a:has-text("Download")`
- Attachments: `button:has-text("Attachment")`, `a:has-text("Attachment")`
- PDF Links: `a[href*=".pdf"]`, `[download]`, `[class*="download"]`

If these selectors don't match your site structure, you may need to adjust them in the script.

## Advanced Usage

### Run in Headless Mode

Edit the script and change:
```python
browser = await p.chromium.launch(headless=True)  # Change to True
```

### Adjust Retry Logic

Edit the `max_retries` parameter in `process_patient_request()`:
```python
await process_patient_request(page, request_info, progress, max_retries=5)
```

### Customize Timeouts

Adjust timeout values in the script:
```python
await page.wait_for_selector(selector, timeout=20000)  # Increase timeout
```

## Files

- `patient_attachment_downloader.py` - Main automation script
- `.env` - Credentials and configuration (not in git)
- `.env.example` - Template for `.env` file
- `progress.json` - Progress tracking (not in git)
- `automation.log` - Log file (not in git)
- `requirements.txt` - Python dependencies

## Notes

- The script uses headful (visible) mode by default for verification
- All downloads are saved in patient-specific folders
- Progress is automatically saved after each patient
- Failed patients are logged but don't stop the script
- The script will continue even if some patients fail
