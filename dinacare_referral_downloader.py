"""
DinaCare Referral Attachment Downloader
This script downloads attachments from referrals created in the last 7 days.
It uses Playwright sync API, filters by date, and tracks downloaded files.
"""

import os
import json
import re
import logging
from datetime import datetime, timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration
LOGIN_URL = "https://app.dinacare.com/login"
INBOX_URL = "https://app.dinacare.com/inbox"
EMAIL = os.getenv("EMAIL", "jdelrio@icarehha.com")
PASSWORD = os.getenv("PASSWORD", "Gfmdc062589*")
DOWNLOAD_DIR = "referral_attachments"
REGISTRY_FILE = "downloaded_files.json"

# Setup logging
logging.basicConfig(
    level=logging.DEBUG,  # Changed to DEBUG to see more details
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('referral_download.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)
# Set console handler to INFO to reduce noise, but keep DEBUG in file
for handler in logger.handlers:
    if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
        handler.setLevel(logging.INFO)


def load_registry():
    """
    Load the downloaded files registry from JSON file.
    Returns a dictionary with downloaded filenames.
    """
    if os.path.exists(REGISTRY_FILE):
        try:
            with open(REGISTRY_FILE, 'r') as f:
                registry = json.load(f)
                logger.info(f"Loaded registry: {len(registry.get('downloaded_files', []))} files already downloaded")
                return registry
        except Exception as e:
            logger.error(f"Error reading registry file: {e}")
            return {"downloaded_files": []}
    return {"downloaded_files": []}


def save_registry(registry):
    """Save the downloaded files registry to JSON file."""
    try:
        with open(REGISTRY_FILE, 'w') as f:
            json.dump(registry, f, indent=2)
        logger.info(f"Registry saved: {len(registry.get('downloaded_files', []))} files tracked")
    except Exception as e:
        logger.error(f"Error saving registry file: {e}")


def is_file_downloaded(filename, registry):
    """Check if a file has already been downloaded."""
    return filename in registry.get("downloaded_files", [])


def mark_file_downloaded(filename, registry):
    """Mark a file as downloaded in the registry."""
    if "downloaded_files" not in registry:
        registry["downloaded_files"] = []
    if filename not in registry["downloaded_files"]:
        registry["downloaded_files"].append(filename)
        save_registry(registry)


def parse_date_from_text(text):
    """
    Parse date from text in MM/DD/YYYY format (primary format).
    Handles formats like "11/04/2025 11:24am" or just "11/04/2025".
    Returns datetime object if found, None otherwise.
    """
    import re
    from datetime import datetime
    
    # Primary format: MM/DD/YYYY (e.g., 03/08/2025 or 11/04/2025 11:24am)
    # Match MM/DD/YYYY followed by optional time
    date_patterns = [
        r'(\d{1,2})/(\d{1,2})/(\d{4})',  # MM/DD/YYYY or M/D/YYYY (matches even with time after)
        r'(\d{4})-(\d{1,2})-(\d{1,2})',  # YYYY-MM-DD (fallback)
    ]
    
    for pattern in date_patterns:
        match = re.search(pattern, text)
        if match:
            try:
                if '/' in match.group(0):
                    # MM/DD/YYYY format - extract just the date part (ignore time)
                    date_str = match.group(0).split()[0] if ' ' in match.group(0) else match.group(0)
                    parts = date_str.split('/')
                    if len(parts) == 3:
                        month, day, year = int(parts[0]), int(parts[1]), int(parts[2])
                        return datetime(year, month, day)
                else:
                    # YYYY-MM-DD format
                    parts = match.group(0).split('-')
                    year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
                    return datetime(year, month, day)
            except:
                continue
    return None


def extract_patient_name_from_card(element):
    """
    Extract patient name from a referral card/row element.
    Looks for names like "Carolyn Oliver", "SYDNEY HANSEN", etc.
    Returns the patient name if found, "Unknown" otherwise.
    """
    try:
        # Strategy 1: Look for patient name in prominent elements (links, headings, strong tags)
        name_selectors = [
            'a',  # Links often contain patient names
            'strong',  # Bold text often contains names
            'h1, h2, h3, h4, h5, h6',  # Headings
            'div[class*="name"]',  # Name-specific divs
            'span[class*="name"]',  # Name-specific spans
        ]
        
        for selector in name_selectors:
            try:
                name_elem = element.query_selector(selector)
                if name_elem:
                    name_text = name_elem.text_content().strip()
                    # Check if it looks like a name (2+ words, capitalized)
                    words = name_text.split()
                    if len(words) >= 2:
                        # Check if first two words are capitalized (like "Carolyn Oliver" or "SYDNEY HANSEN")
                        if words[0][0].isupper() and words[1][0].isupper():
                            # Exclude common non-name words
                            if name_text.lower() not in ['home health', 'tango', 'updated', 'sent', 'requested']:
                                return ' '.join(words[:2])
            except:
                continue
        
        # Strategy 2: Extract from text content - look for capitalized words
        text = element.text_content()
        text_lines = [line.strip() for line in text.split('\n') if line.strip()]
        
        # Look through lines for patient names (ALL CAPS names are common like "BRYON WEST")
        for line in text_lines[:10]:  # Check first 10 lines
            words = line.split()
            if len(words) >= 2:
                # Check if first two words are capitalized (handles both "BRYON WEST" and "Carolyn Oliver")
                first_word = words[0]
                second_word = words[1]
                
                # Check if it's ALL CAPS (like "BRYON WEST") or Proper Case (like "Carolyn Oliver")
                is_all_caps = first_word.isupper() and second_word.isupper() and len(first_word) > 1 and len(second_word) > 1
                is_proper_case = first_word[0].isupper() and second_word[0].isupper() and not first_word.isupper() and not second_word.isupper()
                
                if is_all_caps or is_proper_case:
                    # Make sure it's not a date or common word
                    if not any(char.isdigit() for char in first_word) and \
                       not any(char.isdigit() for char in second_word) and \
                       first_word.lower() not in ['home', 'updated', 'sent', 'requested', 'soc', 'provider', 'selected', 'not'] and \
                       second_word.lower() not in ['health', 'tango', 'updated', 'sent', 'requested', 'soc', 'provider', 'selected']:
                        # Check if it matches common name patterns
                        name_candidate = ' '.join(words[:2])
                        # Stop here - don't include "Home", "Health", etc. that come after the name
                        return name_candidate
        
        # Strategy 3: Look for ALL CAPS names (like "BRYON WEST", "LYDIA CHANDLER")
        # Pattern to match ALL CAPS two-word names
        all_caps_pattern = r'\b([A-Z]{2,}\s+[A-Z]{2,})\b'
        matches = re.findall(all_caps_pattern, text)
        
        for match in matches:
            name_candidate = match.strip()
            words = name_candidate.split()
            if len(words) >= 2:
                # Exclude common non-name words
                if name_candidate.lower() not in ['home health', 'requested soc', 'updated', 'sent', 'provider selected', 'provider not selected']:
                    return name_candidate
        
        # Strategy 4: Look for proper case names (like "Carolyn Oliver")
        # Pattern to match capitalized words
        proper_case_pattern = r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b'
        matches = re.findall(proper_case_pattern, text)
        
        for match in matches:
            name_candidate = match.strip()
            words = name_candidate.split()
            if len(words) >= 2:
                # Exclude common non-name words
                if name_candidate.lower() not in ['home health', 'requested soc', 'updated', 'sent']:
                    return name_candidate
        
        return "Unknown"
        
    except Exception as e:
        logger.warning(f"Error extracting patient name: {e}")
        return "Unknown"


def extract_updated_date_from_row(element, page):
    """
    Extract the "Updated" date from a referral card/row element.
    Reads the "Updated" date from each referral card (format: MM/DD/YYYY).
    Returns datetime object if found, None otherwise.
    """
    try:
        # Strategy 1: Look for text containing "Updated" followed by date
        text = element.text_content()
        
        # Find "Updated" text and extract date immediately after it
        import re
        # Pattern to match "Updated" followed by date (handles "11/04/2025 11:24am" format)
        updated_patterns = [
            r'updated[:\s]*(\d{1,2}/\d{1,2}/\d{4})',  # "Updated: 11/04/2025" or "Updated 11/04/2025 11:24am"
            r'updated[:\s]*(\d{1,2}/\d{1,2}/\d{4})\s*\d{1,2}:\d{2}[ap]m',  # "Updated 11/04/2025 11:24am"
        ]
        
        for pattern in updated_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                date_str = match.group(1)
                date = parse_date_from_text(date_str)
                if date:
                    logger.debug(f"Found Updated date: {date.strftime('%m/%d/%Y')}")
                    return date
        
        # Strategy 2: If it's a table row, look for cells (table structure)
        try:
            cells = element.query_selector_all('td, th')
            if cells:
                # Find dates in cells - Updated column is often the last column
                found_dates = []
                
                # Look for cells containing "Updated" text or dates
                for idx, cell in enumerate(cells):
                    cell_text = cell.text_content().strip()
                    
                    # Check if this cell contains "Updated" text
                    if 'updated' in cell_text.lower():
                        # Look for date in this cell
                        date = parse_date_from_text(cell_text)
                        if date:
                            return date
                        # Try next cell (date might be in next cell)
                        if idx + 1 < len(cells):
                            next_cell_text = cells[idx + 1].text_content().strip()
                            date = parse_date_from_text(next_cell_text)
                            if date:
                                return date
                    
                    # Check if this cell contains a date in MM/DD/YYYY format
                    date = parse_date_from_text(cell_text)
                    if date:
                        found_dates.append((idx, date))
                
                # If we found dates, use the last one (often Updated is last column)
                if found_dates:
                    # Return the date from the last cell
                    last_idx, last_date = found_dates[-1]
                    return last_date
        except:
            pass
        
        # Strategy 3: Find all dates in MM/DD/YYYY format and use the last one
        # (Updated is often the last date column shown)
        all_dates = re.findall(r'(\d{1,2}/\d{1,2}/\d{4})', text)
        if all_dates:
            # Use the last date found (likely the Updated date)
            last_date_str = all_dates[-1]
            date = parse_date_from_text(last_date_str)
            if date:
                logger.debug(f"Using last date found as Updated date: {date.strftime('%m/%d/%Y')}")
                return date
        
        return None
        
    except Exception as e:
        logger.warning(f"Error extracting updated date: {e}")
        return None


def is_within_last_7_days(date_obj):
    """Check if a date is within the last 7 days from today."""
    if date_obj is None:
        return False
    today = datetime.now().date()
    seven_days_ago = today - timedelta(days=7)
    return seven_days_ago <= date_obj.date() <= today


def login(page):
    """
    Step 1: Log into the DinaCare app using credentials.
    """
    logger.info("Step 1: Logging into DinaCare...")
    logger.info(f"Navigating to login page: {LOGIN_URL}")
    
    try:
        # Navigate to login page
        page.goto(LOGIN_URL, wait_until="networkidle", timeout=30000)
        logger.info("Login page loaded")
        
        # Wait for and fill email field
        logger.info("Waiting for email input field...")
        page.wait_for_selector('input[type="email"], input[name*="email"], input[id*="email"]', 
                              timeout=10000, state="visible")
        
        # Fill email
        email_selectors = ['input[type="email"]', 'input[name*="email"]', 'input[id*="email"]']
        email_filled = False
        for selector in email_selectors:
            try:
                page.fill(selector, EMAIL, timeout=5000)
                email_filled = True
                logger.info("Email filled")
                break
            except:
                continue
        
        if not email_filled:
            raise Exception("Could not find email input field")
        
        # Wait for and fill password field
        logger.info("Waiting for password input field...")
        page.wait_for_selector('input[type="password"]', timeout=10000, state="visible")
        page.fill('input[type="password"]', PASSWORD)
        logger.info("Password filled")
        
        # Submit login form
        logger.info("Submitting login form...")
        # Try pressing Enter
        try:
            page.press('input[type="password"]', 'Enter')
        except:
            pass
        
        # Try clicking login button
        login_selectors = ['button[type="submit"]', 'button:has-text("Login")', 'form button']
        login_clicked = False
        for selector in login_selectors:
            try:
                button = page.wait_for_selector(selector, timeout=5000, state="visible")
                if button:
                    button.click()
                    login_clicked = True
                    break
            except:
                continue
        
        # Wait for navigation after login
        logger.info("Waiting for login to complete...")
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        
        # Wait a bit for redirects
        page.wait_for_timeout(3000)
        
        # Verify login success
        current_url = page.url
        logger.info(f"Current URL after login: {current_url}")
        
        if "login" in current_url.lower():
            raise Exception("Login failed - still on login page")
        
        logger.info("✓ Login successful")
        
    except Exception as e:
        logger.error(f"✗ Login failed: {e}")
        raise


def navigate_to_referrals_page(page):
    """
    Step 2: Navigate to the page that lists all referrals.
    """
    logger.info("Step 2: Navigating to referrals page...")
    
    try:
        # Navigate to inbox URL
        logger.info(f"Navigating to: {INBOX_URL}")
        page.goto(INBOX_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)  # Wait for page to load
        
        # Wait for referrals list to appear
        logger.info("Waiting for referrals list to load...")
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        page.wait_for_timeout(2000)  # Additional wait for dynamic content
        
        logger.info("✓ Referrals page loaded")
        
    except Exception as e:
        logger.error(f"✗ Failed to navigate to referrals page: {e}")
        raise


def get_referrals_from_last_7_days(page):
    """
    Step 3: Identify and select only referrals with "Updated" date within the last 7 days.
    Returns a list of referral information including name, updated date, and element.
    """
    logger.info("Step 3: Finding referrals with 'Updated' date from the last 7 days...")
    
    today = datetime.now()
    seven_days_ago = today - timedelta(days=7)
    logger.info(f"Looking for referrals updated between {seven_days_ago.strftime('%m/%d/%Y')} and {today.strftime('%m/%d/%Y')}")
    
    # Wait for page to fully load
    page.wait_for_load_state("domcontentloaded", timeout=15000)
    page.wait_for_timeout(3000)
    
    # Try to wait for referral cards to appear
    logger.info("Waiting for referral cards to load...")
    try:
        # Wait for any card-like element to appear
        page.wait_for_selector('div[class*="card"], div[class*="referral"], tr, div[role="row"]', timeout=10000, state="visible")
    except:
        logger.warning("Could not find referral cards with standard selectors, continuing anyway...")
    
    # Additional wait for dynamic content
    page.wait_for_timeout(2000)
    
    referrals = []
    
    # Wait a bit longer for dynamic content to load
    page.wait_for_timeout(5000)  # Wait 5 seconds for cards to load
    
    # Strategy 0: Use JavaScript to find all elements containing patient names and dates
    logger.info("Trying JavaScript-based approach to find referral cards...")
    try:
        # Find all elements that contain both patient names and dates
        card_info = page.evaluate('''() => {
            const results = [];
            const allElements = document.querySelectorAll('*');
            
            for (const elem of allElements) {
                const text = elem.textContent || '';
                // Look for ALL CAPS two-word names (like "BRYON WEST", "LYDIA CHANDLER")
                const namePattern = /\\b([A-Z]{2,}\\s+[A-Z]{2,})\\b/;
                const datePattern = /\\b(\\d{1,2}\\/\\d{1,2}\\/\\d{4})\\b/;
                
                if (namePattern.test(text) && datePattern.test(text) && text.length > 50) {
                    // Check if it contains "Updated" text
                    if (text.toLowerCase().includes('updated')) {
                        // Try to find a unique selector for this element
                        let selector = '';
                        if (elem.id) {
                            selector = '#' + elem.id;
                        } else if (elem.className) {
                            const classes = elem.className.split(' ').filter(c => c).slice(0, 2);
                            if (classes.length > 0) {
                                selector = '.' + classes.join('.');
                            }
                        }
                        
                        results.push({
                            text: text.substring(0, 500),
                            tagName: elem.tagName.toLowerCase(),
                            selector: selector || elem.tagName.toLowerCase(),
                            className: elem.className || '',
                            index: results.length
                        });
                    }
                }
            }
            
            return results;
        }''')
        
        if card_info and len(card_info) > 0:
            logger.info(f"Found {len(card_info)} potential referral cards using JavaScript approach")
            for info in card_info:
                logger.info(f"  Card {info['index']+1}: {info['tagName']} {info['selector']} - Text preview: {info['text'][:100]}")
            
            # Try to find these elements using their selectors
            for info in card_info:
                try:
                    # Try to find element by selector
                    if info['selector'] and info['selector'] != info['tagName']:
                        # Try to find by class name
                        if '.' in info['selector']:
                            elements = page.query_selector_all(info['selector'])
                            if elements:
                                logger.info(f"Found {len(elements)} elements using selector from JavaScript: {info['selector']}")
                                # Process these elements
                                for element in elements:
                                    text = element.text_content()
                                    if text and len(text.strip()) > 50 and 'updated' in text.lower():
                                        # This looks like a referral card
                                        patient_name = extract_patient_name_from_card(element)
                                        if patient_name != "Unknown":
                                            updated_date = extract_updated_date_from_row(element, page)
                                            if updated_date and is_within_last_7_days(updated_date):
                                                referral_info = {
                                                    'element': element,
                                                    'patient_name': patient_name,
                                                    'date': updated_date,
                                                    'updated_date': updated_date,
                                                    'text': text[:200]
                                                }
                                                referrals.append(referral_info)
                                                logger.info(f"✓ Found referral: {patient_name} (Updated: {updated_date.strftime('%m/%d/%Y')}) - Will process")
                except Exception as e:
                    logger.warning(f"Error processing card from JavaScript info: {e}")
                    continue
    except Exception as e:
        logger.warning(f"JavaScript approach failed: {e}")
    
    # Strategy 1: Direct text-based search for patient names
    logger.info("Trying direct text-based search for patient names...")
    try:
        # Find all div, section, article, and tr elements (likely to contain cards)
        # Skip script, style, and other non-content elements
        candidate_selectors = ['div', 'section', 'article', 'tr', 'li']
        all_elements = []
        for selector in candidate_selectors:
            try:
                elements = page.query_selector_all(selector)
                all_elements.extend(elements)
            except:
                continue
        
        logger.info(f"Searching through {len(all_elements)} candidate elements for patient names...")
        
        for element in all_elements:
            try:
                # Skip if element is not visible
                if not element.is_visible():
                    continue
                
                text = element.text_content()
                if not text or len(text.strip()) < 50:
                    continue
                
                # Look for ALL CAPS two-word names (like "BRYON WEST", "LYDIA CHANDLER")
                all_caps_name_pattern = r'\b([A-Z]{2,}\s+[A-Z]{2,})\b'
                date_pattern = r'\b(\d{1,2}/\d{1,2}/\d{4})\b'
                
                if re.search(all_caps_name_pattern, text) and re.search(date_pattern, text):
                    # Check if it contains "Updated" text
                    if 'updated' in text.lower():
                        # This looks like a referral card
                        patient_name = extract_patient_name_from_card(element)
                        if patient_name != "Unknown":
                            # Clean up patient name IMMEDIATELY - remove "Home", "Health", etc. that might be appended
                            # Split by common suffixes and take only the first part (the actual name)
                            patient_name = patient_name.split('Home')[0].split('Health')[0].split('tango')[0].split('Sent')[0].split('Updated')[0].strip()
                            
                            # Skip if name is too short
                            if len(patient_name.split()) < 2:
                                continue
                            
                            # Skip invalid names - check if it contains status words
                            name_lower = patient_name.lower()
                            invalid_words = ['statuses', 'progress', 'select', 'all', 'provider', 'accepted', 'modification', 'evaluating', 'pending', 'fax', 'failed', 'sent', 'faxing', 'closed', 'admitted', 'canceled', 'declined', 'requested', 'soc']
                            if any(word in name_lower for word in invalid_words):
                                continue
                            
                            # Use cleaned name for deduplication (normalize for comparison)
                            patient_key = patient_name.lower().strip()
                            
                            # Skip if this exact patient name was already processed
                            if patient_key in processed_patients:
                                logger.debug(f"Skipping duplicate: {patient_name} (key: {patient_key})")
                                continue
                            
                            # Also check if we've already processed a similar name (handles "LINDA TRAYNORHome" vs "LINDA TRAYNOR")
                            is_duplicate = False
                            for processed_key in processed_patients:
                                # Check if names are similar (one contains the other)
                                if patient_key in processed_key or processed_key in patient_key:
                                    # If they're the same length or very similar, it's a duplicate
                                    if abs(len(patient_key.split()) - len(processed_key.split())) <= 1:
                                        is_duplicate = True
                                        logger.debug(f"Skipping similar duplicate: {patient_name} (similar to: {processed_key})")
                                        break
                            
                            if is_duplicate:
                                continue
                            
                            # Add to processed set BEFORE extracting date to avoid processing duplicates
                            processed_patients.add(patient_key)
                            
                            updated_date = extract_updated_date_from_row(element, page)
                            if updated_date:
                                logger.info(f"Checking {patient_name} - Updated date: {updated_date.strftime('%m/%d/%Y')}")
                                if is_within_last_7_days(updated_date):
                                        # Store selector info so we can re-find the element after navigation
                                        try:
                                            element_selector = element.evaluate('''el => {
                                                if (el.id) return '#' + el.id;
                                                if (el.className) {
                                                    const classes = el.className.split(' ').filter(c => c).slice(0, 2);
                                                    if (classes.length > 0) return '.' + classes.join('.');
                                                }
                                                return '';
                                            }''')
                                            # Also store text content for re-matching
                                            referral_info = {
                                                'element': element,  # Keep for now, but we'll re-find if needed
                                                'patient_name': patient_name,
                                                'date': updated_date,
                                                'updated_date': updated_date,
                                                'text': text[:200],
                                                'element_selector': element_selector,
                                                'element_text': text[:200]
                                            }
                                        except:
                                            referral_info = {
                                                'element': element,
                                                'patient_name': patient_name,
                                                'date': updated_date,
                                                'updated_date': updated_date,
                                                'text': text[:200]
                                            }
                                        referrals.append(referral_info)
                                        logger.info(f"✓ Found referral: {patient_name} (Updated: {updated_date.strftime('%m/%d/%Y')}) - Will process")
            except:
                continue
        
        if len(referrals) > 0:
            logger.info(f"Found {len(referrals)} referrals using direct text search")
    except Exception as e:
        logger.warning(f"Direct text search failed: {e}")
    
    # Strategy 2: Look for referral cards/rows (try multiple selectors)
    # Based on the screenshot and MUI components, cards are likely in specific containers
    # Exclude MuiGrid-item elements that are just UI components
    referral_selectors = [
        'div[class*="card"]:not([class*="MuiGrid-item"])',  # Card elements (exclude MUI grid items)
        'div[class*="referral"]',  # Referral cards
        'div[role="row"]',  # Row elements
        'div[class*="row"]:not([class*="MuiGrid-item"])',  # Row divs (exclude MUI grid items)
        'tr',  # Table rows (if table structure)
        'li[class*="referral"]',  # List items
        '[data-testid*="referral"]',  # Test ID based
        'div[class*="paper"]',  # MUI Paper components (often used for cards)
        'div[class*="MuiCard"]',  # MUI Card components
    ]
    
    processed_patients = set()  # Track processed patient names to avoid duplicates
    processed_elements_hash = set()  # Track processed elements by hash to avoid duplicates
    
    for selector in referral_selectors:
        try:
            elements = page.query_selector_all(selector)
            if elements:
                logger.info(f"Found {len(elements)} elements using selector: {selector}")
                
                for idx, element in enumerate(elements):
                    try:
                        # Create a hash of the element to avoid processing duplicates
                        try:
                            element_hash = element.evaluate('el => el.outerHTML.substring(0, 200)')
                            if element_hash in processed_elements_hash:
                                continue
                            processed_elements_hash.add(element_hash)
                        except:
                            pass
                        
                        # Get text content
                        text = element.text_content()
                        if not text or len(text.strip()) < 10:
                            logger.info(f"Element {idx+1} (selector: {selector}): Skipped - text too short or empty. Text length: {len(text.strip()) if text else 0}")
                            # Try to get innerHTML to see what the element contains
                            try:
                                html_preview = element.evaluate('el => el.outerHTML.substring(0, 200)')
                                logger.debug(f"  Element HTML preview: {html_preview}")
                            except:
                                pass
                            continue
                        
                        # Log first 300 chars of text for debugging
                        logger.info(f"Element {idx+1} (selector: {selector}): Text preview: {text[:300]}")
                        
                        # First, extract patient name from the card/row
                        # Patient names are like "Carolyn Oliver", "SYDNEY HANSEN", etc.
                        patient_name = extract_patient_name_from_card(element)
                        
                        # Skip if we can't find a patient name
                        if patient_name == "Unknown":
                            logger.info(f"Element {idx+1}: Could not extract patient name. Text preview: {text[:150]}")
                            continue
                        
                        logger.info(f"Element {idx+1}: Found patient name: {patient_name}")
                        
                        # Skip if we've already processed this patient
                        patient_key = patient_name.lower()
                        if patient_key in processed_patients:
                            continue
                        processed_patients.add(patient_key)
                        
                        # Extract "Updated" date from the card/row (specifically look for Updated column)
                        updated_date = extract_updated_date_from_row(element, page)
                        
                        # Log what we found for debugging
                        if updated_date:
                            logger.info(f"Checking {patient_name} - Updated date: {updated_date.strftime('%m/%d/%Y')}")
                        else:
                            logger.warning(f"Could not find Updated date for {patient_name}. Element text preview: {text[:200]}")
                            # Don't skip - let's see what dates are in the text
                            # Try to find any date in the text
                            all_dates = re.findall(r'(\d{1,2}/\d{1,2}/\d{4})', text)
                            if all_dates:
                                logger.warning(f"  Found dates in text: {all_dates}")
                            continue
                        
                        # Check if "Updated" date is within last 7 days
                        if updated_date and is_within_last_7_days(updated_date):
                            referral_info = {
                                'element': element,
                                'patient_name': patient_name,
                                'date': updated_date,
                                'updated_date': updated_date,  # Also store as updated_date
                                'text': text[:200]
                            }
                            referrals.append(referral_info)
                            logger.info(f"✓ Found referral: {patient_name} (Updated: {updated_date.strftime('%m/%d/%Y')}) - Will process")
                        elif updated_date:
                            logger.info(f"  Skipped {patient_name} - Updated date {updated_date.strftime('%m/%d/%Y')} is not within last 7 days")
                    except Exception as e:
                        logger.warning(f"Error processing element: {e}")
                        continue
                
                # If we found referrals with this selector and processed enough elements, 
                # we can try the next selector to make sure we catch all cards
                # (Don't break - continue trying other selectors to ensure we get all cards)
        except Exception as e:
            logger.warning(f"Error with selector {selector}: {e}")
            continue
    
    logger.info(f"✓ Found {len(referrals)} referrals with 'Updated' date from the last 7 days")
    return referrals


def open_referral_details(page, referral_info):
    """
    Step 4a: Click the referral card/name to open its detail page.
    Tries multiple strategies to find a clickable element.
    Re-finds the element if it's not attached to the DOM.
    """
    patient_name = referral_info['patient_name']
    logger.info(f"Opening referral details for: {patient_name}")
    
    try:
        element = referral_info.get('element')
        
        # Check if element is still attached to DOM, if not, try to re-find it
        try:
            if element:
                # Try to check if element is attached
                element.is_visible()
        except:
            # Element is not attached, try to re-find it
            logger.info(f"Element not attached, re-finding referral card for: {patient_name}")
            # Navigate back to referrals page first
            try:
                page.goto(INBOX_URL, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)
            except:
                pass
            
            # Try to find the element by patient name
            try:
                # Find all cards and look for one with this patient name
                all_cards = page.query_selector_all('div[class*="MuiCard"]')
                for card in all_cards:
                    text = card.text_content()
                    if patient_name.upper() in text.upper() and 'updated' in text.lower():
                        element = card
                        break
            except:
                pass
        
        if not element:
            raise Exception("Could not find referral card element")
        
        # Scroll element into view
        element.scroll_into_view_if_needed()
        page.wait_for_timeout(1000)
        
        # Strategy 1: Try to find and click on the patient name link
        try:
            # Look for a link containing the patient name
            name_link = element.query_selector(f'a:has-text("{patient_name}")')
            if name_link and name_link.is_visible():
                name_link.click()
                logger.info(f"Clicked on patient name link for: {patient_name}")
                page.wait_for_load_state("domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)
                logger.info(f"✓ Referral details page loaded for: {patient_name}")
                return True
        except:
            pass
        
        # Strategy 2: Try to find any clickable link in the element
        try:
            link = element.query_selector('a')
            if link and link.is_visible():
                link.click()
                logger.info(f"Clicked on link in card for: {patient_name}")
                page.wait_for_load_state("domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)
                logger.info(f"✓ Referral details page loaded for: {patient_name}")
                return True
        except:
            pass
        
        # Strategy 3: Click on the card element itself
        element.click()
        logger.info(f"Clicked on referral card for: {patient_name}")
        
        # Wait for details page to load
        page.wait_for_load_state("domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)  # Wait for page to fully load
        
        # Try to wait for network idle
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except:
            pass
        
        logger.info(f"✓ Referral details page loaded for: {patient_name}")
        return True
        
    except Exception as e:
        logger.error(f"✗ Failed to open referral for {patient_name}: {e}")
        return False


def find_attachments_section(page):
    """
    Step 4b: Locate the "Attachments" section on the referral detail page.
    Uses resilient selectors to find the section.
    Returns the section element if found, None otherwise.
    """
    logger.info("Finding Attachments section...")
    
    try:
        # Wait for page to load
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        page.wait_for_timeout(2000)
        
        # Strategy 1: Look for "Attachments" heading
        attachment_selectors = [
            'section:has-text("Attachments")',
            'div:has-text("Attachments")',
            '*:has(> h2:has-text("Attachments"))',
            '*:has(> h3:has-text("Attachments"))',
            '*:has(> h4:has-text("Attachments"))',
            '[class*="attachment"][class*="section"]',
            '[id*="attachment"]',
            '.attachments-section',
            '#attachments',
        ]
        
        for selector in attachment_selectors:
            try:
                section = page.wait_for_selector(selector, timeout=5000, state="visible")
                if section:
                    section.scroll_into_view_if_needed()
                    page.wait_for_timeout(1000)
                    logger.info("✓ Found Attachments section")
                    return section
            except:
                continue
        
        # Strategy 2: Search all elements for "Attachments" text
        logger.info("Trying fallback: searching for 'Attachments' text...")
        all_elements = page.query_selector_all('*')
        for element in all_elements:
            try:
                text = element.text_content()
                if text and "attachment" in text.lower() and len(text) < 200:
                    tag_name = element.evaluate('el => el.tagName.toLowerCase()')
                    if tag_name in ['section', 'div', 'article']:
                        element.scroll_into_view_if_needed()
                        page.wait_for_timeout(1000)
                        logger.info("✓ Found Attachments section (fallback)")
                        return element
            except:
                continue
        
        # Strategy 3: Scroll to bottom
        logger.warning("Attachments section not found, scrolling to bottom...")
        page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
        page.wait_for_timeout(2000)
        
        return None
        
    except Exception as e:
        logger.warning(f"Error finding attachments section: {e}")
        return None


def find_download_buttons_in_section(section, page):
    """
    Step 4c: Find all download buttons/icons within the Attachments section.
    Uses multiple strategies to locate download buttons.
    """
    logger.info("Looking for download buttons/icons in Attachments section...")
    
    download_buttons = []
    
    # Strategy 1: Search within the Attachments section (if found)
    if section:
        download_selectors = [
            'button[class*="download"]',
            'a[class*="download"]',
            'button svg[class*="download"]',
            'a svg[class*="download"]',
            'button[aria-label*="download" i]',
            'a[aria-label*="download" i]',
            'button[title*="download" i]',
            'a[title*="download" i]',
        ]
        
        for selector in download_selectors:
            try:
                buttons = section.query_selector_all(selector)
                for button in buttons:
                    try:
                        if button.is_visible() and button.is_enabled():
                            # Check that it's not a navigation button
                            button_text = button.text_content().lower()
                            button_aria = (button.get_attribute('aria-label') or '').lower()
                            button_title = (button.get_attribute('title') or '').lower()
                            
                            # Skip navigation buttons
                            if any(word in button_text or word in button_aria or word in button_title 
                                   for word in ['back', 'close', 'cancel', 'drawer', 'menu', 'navigation']):
                                continue
                            
                            # Check if button is near PDF text
                            try:
                                parent_text = button.evaluate('''el => {
                                    let parent = el.parentElement;
                                    let text = '';
                                    for (let i = 0; i < 3 && parent; i++) {
                                        text += parent.textContent || '';
                                        parent = parent.parentElement;
                                    }
                                    return text.toLowerCase();
                                }''')
                                
                                # Only include if near PDF or attachment text
                                if '.pdf' in parent_text or 'pdf' in parent_text or 'attachment' in parent_text:
                                    download_buttons.append(button)
                            except:
                                # If we can't check, include it anyway if it has download in selector
                                download_buttons.append(button)
                    except:
                        continue
            except:
                continue
    
    # Strategy 2: Search for PDF links directly (most reliable)
    logger.info("Searching for PDF links and download buttons...")
    try:
        # Look for links that point to PDFs or have download attributes
        pdf_links = page.query_selector_all('a[href*=".pdf"], a[href*="pdf"], a[download], a[href$=".pdf"]')
        for link in pdf_links:
            try:
                if link.is_visible():
                    href = link.get_attribute('href')
                    if href and ('.pdf' in href.lower() or link.get_attribute('download')):
                        # Check if it's in the attachments section
                        parent_text = link.evaluate('''el => {
                            let parent = el.parentElement;
                            let text = '';
                            for (let i = 0; i < 5 && parent; i++) {
                                text += parent.textContent || '';
                                parent = parent.parentElement;
                            }
                            return text.toLowerCase();
                        }''')
                        if 'attachment' in parent_text or 'pdf' in parent_text:
                            download_buttons.append(link)
            except:
                continue
        
        if len(download_buttons) > 0:
            logger.info(f"Found {len(download_buttons)} PDF link(s) directly")
    except Exception as e:
        logger.warning(f"Error finding PDF links: {e}")
    
    # Strategy 3: Search entire page for PDF filenames and nearby download buttons
    if len(download_buttons) == 0:
        logger.info("No download buttons found in section, searching entire page for PDFs and download buttons...")
        
        # Use JavaScript to find all elements containing PDF text and their nearby buttons
        try:
            # Find all elements with PDF in text
            pdf_info = page.evaluate('''() => {
                const results = [];
                const allElements = document.querySelectorAll('*');
                
                for (const elem of allElements) {
                    const text = elem.textContent || '';
                    if (text.toLowerCase().includes('.pdf') && text.length < 300) {
                        // Look for button/link in parent or siblings
                        let parent = elem.parentElement;
                        if (parent) {
                            const buttons = parent.querySelectorAll('button, a');
                            for (const btn of buttons) {
                                if (btn.offsetParent !== null) { // is visible
                                    results.push({
                                        pdfText: text.substring(0, 100),
                                        buttonHtml: btn.outerHTML,
                                        buttonSelector: btn.tagName.toLowerCase() + 
                                            (btn.className ? '.' + btn.className.split(' ')[0] : '') +
                                            (btn.id ? '#' + btn.id : '')
                                    });
                                }
                            }
                        }
                    }
                }
                
                return results;
            }''')
            
            if pdf_info and len(pdf_info) > 0:
                logger.info(f"Found {len(pdf_info)} potential download buttons via PDF text search")
                # Use the button selectors from the JavaScript results
                for info in pdf_info:
                    try:
                        # Try to find the button using the selector generated
                        if info.get('buttonSelector'):
                            try:
                                # Try to find button using the selector
                                btn = page.query_selector(info['buttonSelector'])
                                if btn and btn.is_visible():
                                    download_buttons.append(btn)
                            except:
                                # If selector doesn't work, find all buttons and match by HTML
                                all_buttons = page.query_selector_all('button, a')
                                for btn in all_buttons:
                                    try:
                                        if btn.is_visible():
                                            btn_html = btn.evaluate('el => el.outerHTML')
                                            if info['buttonHtml'] in btn_html or btn_html in info['buttonHtml']:
                                                download_buttons.append(btn)
                                                break
                                    except:
                                        continue
                    except:
                        continue
        except Exception as e:
            logger.warning(f"Error in JavaScript search: {e}")
    
    # Strategy 4: Fallback - search entire page for any download buttons/icons
    if len(download_buttons) == 0:
        logger.info("Trying fallback: searching entire page for download buttons...")
        download_selectors = [
            'button svg[class*="download"]',
            'a svg[class*="download"]',
            'button[aria-label*="download" i]',
            'a[aria-label*="download" i]',
            'button[title*="download" i]',
            'a[title*="download" i]',
            'button:has(svg)',
            'a:has(svg)',
        ]
        
        for selector in download_selectors:
            try:
                buttons = page.query_selector_all(selector)
                for button in buttons:
                    try:
                        if button.is_visible():
                            # Check if nearby text contains PDF
                            nearby_text = button.evaluate('el => el.parentElement ? el.parentElement.textContent : ""')
                            if nearby_text and '.pdf' in nearby_text.lower():
                                download_buttons.append(button)
                    except:
                        continue
            except:
                continue
    
    # Strategy 5: Last resort - find any button/link near "Attachments" text
    if len(download_buttons) == 0:
        logger.info("Trying last resort: finding any clickable elements on page...")
        try:
            # Find elements with "Attachments" text and look for buttons nearby
            all_buttons = page.query_selector_all('button, a')
            for button in all_buttons:
                try:
                    if button.is_visible():
                        # Check if button is in a section with PDF text
                        parent_text = button.evaluate('''el => {
                            let parent = el.parentElement;
                            let text = "";
                            for (let i = 0; i < 3 && parent; i++) {
                                text += parent.textContent || "";
                                parent = parent.parentElement;
                            }
                            return text;
                        }''')
                        if parent_text and ('.pdf' in parent_text.lower() or 'attachment' in parent_text.lower()):
                            download_buttons.append(button)
                except:
                    continue
        except:
            pass
    
    # Remove duplicates by comparing outerHTML
    unique_buttons = []
    seen = set()
    for button in download_buttons:
        try:
            btn_html = button.evaluate('el => el.outerHTML')
            if btn_html not in seen:
                seen.add(btn_html)
                unique_buttons.append(button)
        except:
            continue
    
    logger.info(f"Found {len(unique_buttons)} download button(s)/icon(s)")
    return unique_buttons


def download_attachment(page, download_button, patient_name, registry):
    """
    Step 4d: Download a single attachment file.
    Checks registry before downloading to avoid duplicates.
    """
    try:
        # Get button information
        button_text = download_button.text_content()
        button_aria_label = download_button.get_attribute('aria-label')
        button_info = button_text or button_aria_label or "Download"
        
        # Skip if it's not a download button (navigation, etc.)
        button_info_lower = button_info.lower()
        if any(word in button_info_lower for word in ['back', 'close', 'cancel', 'drawer', 'menu', 'navigation', 'open']):
            logger.info(f"Skipping non-download button: {button_info}")
            return False
        
        logger.info(f"Attempting to download: {button_info}")
        
        # Log button details for debugging
        try:
            tag_name = download_button.evaluate('el => el.tagName.toLowerCase()')
            class_name = download_button.get_attribute('class') or ''
            aria_label = download_button.get_attribute('aria-label') or ''
            logger.debug(f"Button details - Tag: {tag_name}, Class: {class_name[:50]}, Aria-label: {aria_label}")
        except:
            pass
        
        # Check if it's a link with href
        is_link = download_button.evaluate('el => el.tagName.toLowerCase() === "a"')
        href = None
        if is_link:
            href = download_button.get_attribute('href')
            logger.debug(f"Link href: {href}")
            if href and (href.endswith('.pdf') or '.pdf' in href.lower()):
                # Direct link to PDF, use it
                logger.info(f"Found direct PDF link: {href}")
                try:
                    # Download directly using the href
                    response = page.request.get(href)
                    if response.ok:
                        filename = href.split('/')[-1].split('?')[0]
                        if not filename or not filename.endswith('.pdf'):
                            filename = f"attachment_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
                        
                        # Check if already downloaded
                        if is_file_downloaded(filename, registry):
                            logger.info(f"Skipped (already downloaded): {filename}")
                            return False
                        
                        # Save file
                        patient_folder = os.path.join(DOWNLOAD_DIR, patient_name)
                        os.makedirs(patient_folder, exist_ok=True)
                        filepath = os.path.join(patient_folder, filename)
                        
                        # Handle duplicates
                        if os.path.exists(filepath):
                            base_name, ext = os.path.splitext(filename)
                            counter = 1
                            while os.path.exists(filepath):
                                new_filename = f"{base_name}_{counter}{ext}"
                                filepath = os.path.join(patient_folder, new_filename)
                                counter += 1
                            filename = os.path.basename(filepath)
                        
                        with open(filepath, 'wb') as f:
                            f.write(response.body())
                        
                        mark_file_downloaded(filename, registry)
                        logger.info(f"Downloaded: {filename}")
                        return True
                except Exception as e:
                    logger.warning(f"Error downloading from link: {e}")
        
        # Try alternative approaches for buttons that might not trigger direct downloads
        # Strategy 1: Try right-click context menu (if it's a link)
        if is_link and href:
            try:
                logger.info(f"Trying right-click download for link: {href}")
                # Right-click and select download option if available
                download_button.click(button="right")
                page.wait_for_timeout(1000)
                # Look for "Save link as" or similar option (this is browser-specific)
                # For now, try direct download via HTTP request
                try:
                    response = page.request.get(href)
                    if response.ok:
                        filename = href.split('/')[-1].split('?')[0]
                        if not filename or not filename.endswith('.pdf'):
                            filename = f"attachment_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
                        
                        # Check if already downloaded
                        if is_file_downloaded(filename, registry):
                            logger.info(f"Skipped (already downloaded): {filename}")
                            return False
                        
                        # Save file
                        patient_folder = os.path.join(DOWNLOAD_DIR, patient_name)
                        os.makedirs(patient_folder, exist_ok=True)
                        filepath = os.path.join(patient_folder, filename)
                        
                        # Handle duplicates
                        if os.path.exists(filepath):
                            base_name, ext = os.path.splitext(filename)
                            counter = 1
                            while os.path.exists(filepath):
                                new_filename = f"{base_name}_{counter}{ext}"
                                filepath = os.path.join(patient_folder, new_filename)
                                counter += 1
                            filename = os.path.basename(filepath)
                        
                        with open(filepath, 'wb') as f:
                            f.write(response.body())
                        
                        mark_file_downloaded(filename, registry)
                        logger.info(f"Downloaded: {filename}")
                        return True
                except Exception as e:
                    logger.warning(f"Error downloading via HTTP request: {e}")
            except:
                pass
        
        # Strategy 2: Set up download listener with longer timeout
        try:
            logger.info(f"Setting up download listener for button click...")
            with page.expect_download(timeout=60000) as download_info:
                # Scroll button into view
                download_button.scroll_into_view_if_needed()
                page.wait_for_timeout(500)
                
                # Try clicking the parent element if button is an SVG icon
                try:
                    tag_name = download_button.evaluate('el => el.tagName.toLowerCase()')
                    if tag_name == 'svg':
                        # Click parent element
                        try:
                            parent = page.evaluate('''(svg) => {
                                const parent = svg.parentElement;
                                if (parent && (parent.tagName.toLowerCase() === 'button' || parent.tagName.toLowerCase() === 'a')) {
                                    return parent.outerHTML.substring(0, 200);
                                }
                                return null;
                            }''', download_button)
                            if parent:
                                # Find the parent button/link
                                parent_selector = download_button.evaluate('''el => {
                                    const parent = el.parentElement;
                                    if (parent) {
                                        if (parent.id) return "#" + parent.id;
                                        if (parent.className) {
                                            const classes = parent.className.split(" ").filter(c => c).slice(0, 2);
                                            if (classes.length > 0) return "." + classes.join(".");
                                        }
                                    }
                                    return null;
                                }''')
                                if parent_selector:
                                    parent_elem = page.query_selector(parent_selector)
                                    if parent_elem:
                                        parent_elem.click()
                                    else:
                                        download_button.click()
                                else:
                                    download_button.click()
                            else:
                                download_button.click()
                        except:
                            download_button.click()
                    else:
                        download_button.click()
                except:
                    download_button.click()
                
                page.wait_for_timeout(2000)  # Wait longer for download to start
        
            download = download_info.value
            logger.info(f"Download started: {download.suggested_filename if download.suggested_filename else 'unknown'}")
        except PlaywrightTimeoutError:
            logger.warning(f"Timeout waiting for download - button may not trigger download")
            # Try to get the href if it's a link and download directly
            if is_link:
                try:
                    href = download_button.get_attribute('href')
                    if href:
                        logger.info(f"Trying direct download from href: {href}")
                        # Try to download via HTTP request
                        response = page.request.get(href)
                        if response.ok and response.headers.get('content-type', '').startswith('application/pdf'):
                            filename = href.split('/')[-1].split('?')[0]
                            if not filename or not filename.endswith('.pdf'):
                                filename = f"attachment_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
                            
                            # Check if already downloaded
                            if is_file_downloaded(filename, registry):
                                logger.info(f"Skipped (already downloaded): {filename}")
                                return False
                            
                            # Save file
                            patient_folder = os.path.join(DOWNLOAD_DIR, patient_name)
                            os.makedirs(patient_folder, exist_ok=True)
                            filepath = os.path.join(patient_folder, filename)
                            
                            # Handle duplicates
                            if os.path.exists(filepath):
                                base_name, ext = os.path.splitext(filename)
                                counter = 1
                                while os.path.exists(filepath):
                                    new_filename = f"{base_name}_{counter}{ext}"
                                    filepath = os.path.join(patient_folder, new_filename)
                                    counter += 1
                                filename = os.path.basename(filepath)
                            
                            with open(filepath, 'wb') as f:
                                f.write(response.body())
                            
                            mark_file_downloaded(filename, registry)
                            logger.info(f"Downloaded: {filename}")
                            return True
                except Exception as e:
                    logger.warning(f"Error downloading via HTTP request after timeout: {e}")
            return False
        
        # Get the suggested filename
        filename = download.suggested_filename
        if not filename:
            filename = f"attachment_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        
        # Ensure filename has .pdf extension
        if not filename.lower().endswith(('.pdf', '.doc', '.docx', '.xls', '.xlsx')):
            filename += '.pdf'
        
        # Check if file already downloaded
        if is_file_downloaded(filename, registry):
            logger.info(f"Skipped (already downloaded): {filename}")
            download.cancel()  # Cancel the download
            return False
        
        # Create patient-specific folder
        patient_folder = os.path.join(DOWNLOAD_DIR, patient_name)
        os.makedirs(patient_folder, exist_ok=True)
        
        # Save file
        filepath = os.path.join(patient_folder, filename)
        
        # Handle duplicate filenames
        if os.path.exists(filepath):
            base_name, ext = os.path.splitext(filename)
            counter = 1
            while os.path.exists(filepath):
                new_filename = f"{base_name}_{counter}{ext}"
                filepath = os.path.join(patient_folder, new_filename)
                counter += 1
            filename = os.path.basename(filepath)
        
        download.save_as(filepath)
        
        # Mark as downloaded
        mark_file_downloaded(filename, registry)
        
        logger.info(f"Downloaded: {filename}")
        return True
        
    except PlaywrightTimeoutError:
        logger.warning("Timeout waiting for download")
        return False
    except Exception as e:
        logger.warning(f"Error downloading attachment: {e}")
        return False


def download_all_attachments(page, patient_name, registry):
    """
    Step 4: Download all attachments from the current referral.
    Finds the "Attachments" section and downloads every attachment file.
    """
    logger.info(f"Downloading attachments for: {patient_name}")
    
    try:
        # Find the Attachments section
        attachments_section = find_attachments_section(page)
        
        if not attachments_section:
            logger.warning(f"⚠ Attachments section not found for {patient_name}")
            # Try scrolling to bottom anyway
            page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
            page.wait_for_timeout(2000)
            attachments_section = find_attachments_section(page)
        
        # Find all download buttons
        download_buttons = find_download_buttons_in_section(attachments_section, page)
        
        if len(download_buttons) == 0:
            logger.warning(f"⚠ No download buttons found for {patient_name}")
            return 0
        
        # Download each attachment
        downloaded_count = 0
        for idx, button in enumerate(download_buttons):
            try:
                logger.info(f"Downloading attachment {idx+1}/{len(download_buttons)}...")
                success = download_attachment(page, button, patient_name, registry)
                if success:
                    downloaded_count += 1
                
                # Wait between downloads
                page.wait_for_timeout(2000)
            except Exception as e:
                logger.warning(f"Error downloading attachment {idx+1}: {e}")
                continue
        
        if downloaded_count == 0:
            logger.warning(f"⚠ No attachments downloaded for {patient_name}")
        else:
            logger.info(f"✓ Downloaded {downloaded_count} attachment(s) for {patient_name}")
        
        return downloaded_count
        
    except Exception as e:
        logger.error(f"✗ Error downloading attachments for {patient_name}: {e}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return 0


def process_referral(page, referral_info, registry):
    """
    Process a single referral: open it and download all attachments.
    Returns the number of attachments downloaded.
    Re-finds the referral card each time to avoid detached element issues.
    """
    patient_name = referral_info['patient_name']
    referral_date = referral_info['date']
    
    logger.info(f"\n{'='*60}")
    logger.info(f"Processing referral: {patient_name} (Updated: {referral_date.strftime('%m/%d/%Y')})")
    logger.info(f"{'='*60}")
    
    # Always navigate to referrals page first to ensure we're on the right page
    try:
        page.goto(INBOX_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
    except:
        navigate_to_referrals_page(page)
    
    # Re-find the referral card by patient name (element may be detached)
    # Wait for page to load
    page.wait_for_load_state("domcontentloaded", timeout=15000)
    page.wait_for_timeout(3000)
    
    try:
        all_cards = page.query_selector_all('div[class*="MuiCard"]')
        referral_element = None
        
        # Clean patient name for matching (remove "Home", etc.)
        clean_name = patient_name.split('Home')[0].split('Health')[0].strip()
        
        for card in all_cards:
            text = card.text_content()
            # Match using cleaned name (case-insensitive)
            if clean_name.upper() in text.upper() and 'updated' in text.lower():
                # Verify it's the right card by checking the date
                card_date = extract_updated_date_from_row(card, page)
                if card_date and card_date.date() == referral_date.date():
                    # Also verify the patient name matches
                    card_name = extract_patient_name_from_card(card)
                    if card_name != "Unknown":
                        card_name_clean = card_name.split('Home')[0].split('Health')[0].strip()
                        if card_name_clean.lower() == clean_name.lower():
                            referral_element = card
                            break
        
        if not referral_element:
            logger.warning(f"⏭ Could not re-find referral card for {patient_name}")
            return 0
        
        # Update referral_info with the fresh element and cleaned name
        referral_info['element'] = referral_element
        referral_info['patient_name'] = clean_name  # Use cleaned name
    except Exception as e:
        logger.warning(f"Error re-finding referral card: {e}")
        return 0
    
    # Open referral details
    if not open_referral_details(page, referral_info):
        logger.warning(f"⏭ Skipping {patient_name} - could not open referral details")
        return 0
    
    # Download all attachments
    downloaded_count = download_all_attachments(page, patient_name, registry)
    
    return downloaded_count


def main():
    """
    Main function that orchestrates the entire automation workflow.
    Uses Playwright sync API for synchronous execution.
    """
    print("Processing referrals with 'Updated' date within the last 7 days...")
    print("Reading each referral card's Updated date (format: MM/DD/YYYY)")
    print("Opening referrals and downloading all attached documents/PDFs...")
    
    # Create download directory
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    logger.info(f"Download directory: {os.path.abspath(DOWNLOAD_DIR)}")
    
    # Load registry
    registry = load_registry()
    
    # Launch browser in visible mode
    logger.info("Launching browser in visible mode...")
    
    with sync_playwright() as p:
        try:
            # Launch browser in visible mode
            browser = p.chromium.launch(headless=False)
            logger.info("Browser launched successfully - you should see the browser window")
            
            # Create context with download acceptance
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()
            logger.info("Page created successfully")
            
            try:
                # Step 1: Login
                login(page)
                
                # Step 2: Navigate to referrals page
                navigate_to_referrals_page(page)
                
                # Step 3: Get referrals from last 7 days
                referrals = get_referrals_from_last_7_days(page)
                
                if not referrals:
                    logger.warning("No referrals found from the last 7 days")
                    return
                
                # Step 4: Process each referral
                logger.info(f"\nProcessing {len(referrals)} referrals from the last 7 days...")
                total_processed = 0
                total_downloaded = 0
                
                for idx, referral in enumerate(referrals):
                    logger.info(f"\nProcessing {idx+1}/{len(referrals)}: {referral['patient_name']}")
                    
                    # Process the referral
                    downloaded_count = process_referral(page, referral, registry)
                    if downloaded_count > 0:
                        total_processed += 1
                        total_downloaded += downloaded_count
                    
                    # Delay between referrals
                    page.wait_for_timeout(3000)
                
                # Summary
                logger.info(f"\n{'='*60}")
                logger.info("✓ Automation completed!")
                logger.info(f"Total referrals processed: {total_processed}/{len(referrals)}")
                logger.info(f"Total attachments downloaded: {total_downloaded}")
                logger.info(f"Files tracked in registry: {len(registry.get('downloaded_files', []))}")
                logger.info(f"{'='*60}")
                
            except Exception as e:
                logger.error(f"Error during automation: {e}")
                import traceback
                logger.error(f"Traceback: {traceback.format_exc()}")
            
            finally:
                # Close browser
                logger.info("Closing browser...")
                browser.close()
                logger.info("✓ Browser closed")
                
        except Exception as e:
            logger.error(f"Fatal error: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            raise


if __name__ == "__main__":
    # Run the automation
    main()

