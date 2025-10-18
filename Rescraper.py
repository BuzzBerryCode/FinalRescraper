import google.generativeai as genai
import requests
import re
import pandas as pd
from supabase import create_client, Client
from datetime import datetime, timedelta
import os
from urllib.parse import urlparse
import mimetypes
import asyncio
import traceback
from tqdm import tqdm
import pillow_heif
from PIL import Image
import io
from typing import Optional
import time
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.live import Live
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TimeElapsedColumn, TimeRemainingColumn
from rich.text import Text
from rich import box


# Initialize Gemini AI
GEMINI_API_KEY = "AIzaSyC8hfog-63G8GZPzdbzcaTf0msx9PeJRDU"
genai.configure(api_key=GEMINI_API_KEY)
gemini_model = genai.GenerativeModel('gemini-2.5-flash-lite')

# Initialize Supabase client
SUPABASE_URL = "https://unovwhgnwenxbyvpevcz.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InVub3Z3aGdud2VueGJ5dnBldmN6Iiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc1MjEzNjU0MCwiZXhwIjoyMDY3NzEyNTQwfQ.bqXWKTR64TRARH2VOrjiQdPnQ7W-8EGJp5RIi7yFmck"
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# ScrapeCreators API Key
SCRAPECREATORS_API_KEY = "wjhGgI14NjNMUuXA92YWXjojozF2"

# --- Constants ---
BUCKET_NAME = "profile-media"
MAX_RECENT_POSTS = 4

# Initialize Rich Console
console = Console()

# ==============================================================================
# --- SCRAPING STATISTICS TRACKER ---
# ==============================================================================

class ScrapingStats:
    """Track and display scraping statistics in real-time."""
    
    def __init__(self):
        self.start_time = time.time()
        self.total_processed = 0
        self.total_success = 0
        self.total_failed = 0
        self.total_skipped_inactive = 0
        self.total_skipped_recent = 0
        self.current_batch = 0
        self.current_creator = ""
        self.current_platform = ""
        self.instagram_success = 0
        self.instagram_failed = 0
        self.tiktok_success = 0
        self.tiktok_failed = 0
        self.errors = []
        
    def increment_success(self, platform):
        self.total_success += 1
        if platform.lower() == "instagram":
            self.instagram_success += 1
        else:
            self.tiktok_success += 1
    
    def increment_failed(self, platform, error_msg=None):
        self.total_failed += 1
        if platform.lower() == "instagram":
            self.instagram_failed += 1
        else:
            self.tiktok_failed += 1
        if error_msg:
            self.errors.append(f"[@{self.current_creator}] {error_msg}")
    
    def get_elapsed_time(self):
        elapsed = time.time() - self.start_time
        hours = int(elapsed // 3600)
        minutes = int((elapsed % 3600) // 60)
        seconds = int(elapsed % 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    
    def get_success_rate(self):
        total = self.total_success + self.total_failed
        if total == 0:
            return 0.0
        return (self.total_success / total) * 100
    
    def generate_dashboard(self):
        """Generate a rich dashboard display."""
        # Create main statistics table
        stats_table = Table(title="📊 Rescraping Statistics", box=box.ROUNDED, show_header=True, 
                           header_style="bold magenta")
        stats_table.add_column("Metric", style="cyan", width=25)
        stats_table.add_column("Value", style="green", width=20)
        
        stats_table.add_row("⏱️  Elapsed Time", self.get_elapsed_time())
        stats_table.add_row("📦 Current Batch", str(self.current_batch))
        stats_table.add_row("👤 Currently Processing", self.current_creator or "None")
        stats_table.add_row("📱 Platform", self.current_platform or "N/A")
        stats_table.add_row("", "")  # Separator
        stats_table.add_row("✅ Total Successful", str(self.total_success))
        stats_table.add_row("❌ Total Failed", str(self.total_failed))
        stats_table.add_row("⏭️  Skipped (Inactive)", str(self.total_skipped_inactive))
        stats_table.add_row("🕒 Skipped (Recent Update)", str(self.total_skipped_recent))
        stats_table.add_row("🎯 Success Rate", f"{self.get_success_rate():.2f}%")
        stats_table.add_row("📊 Total Processed", str(self.total_processed))
        
        # Create platform breakdown table
        platform_table = Table(title="📱 Platform Breakdown", box=box.ROUNDED, show_header=True,
                              header_style="bold blue")
        platform_table.add_column("Platform", style="yellow", width=15)
        platform_table.add_column("Success", style="green", width=10, justify="right")
        platform_table.add_column("Failed", style="red", width=10, justify="right")
        platform_table.add_column("Total", style="cyan", width=10, justify="right")
        
        insta_total = self.instagram_success + self.instagram_failed
        tiktok_total = self.tiktok_success + self.tiktok_failed
        
        platform_table.add_row("Instagram", str(self.instagram_success), str(self.instagram_failed), str(insta_total))
        platform_table.add_row("TikTok", str(self.tiktok_success), str(self.tiktok_failed), str(tiktok_total))
        
        return Panel.fit(
            f"{stats_table}\n\n{platform_table}",
            title="[bold cyan]🔄 BuzzBerry Creator Rescraper Dashboard[/bold cyan]",
            border_style="bright_blue"
        )
    
    def generate_final_report(self):
        """Generate a comprehensive final report."""
        console.print("\n")
        console.rule("[bold green]✨ Rescraping Complete ✨[/bold green]", style="green")
        console.print("\n")
        
        # Summary table
        summary = Table(title="📋 Final Summary Report", box=box.DOUBLE, show_header=True,
                       header_style="bold cyan", title_style="bold green")
        summary.add_column("Category", style="cyan", width=30)
        summary.add_column("Count", style="yellow", width=15, justify="right")
        summary.add_column("Percentage", style="magenta", width=15, justify="right")
        
        total = self.total_success + self.total_failed
        success_pct = (self.total_success / total * 100) if total > 0 else 0
        failed_pct = (self.total_failed / total * 100) if total > 0 else 0
        
        summary.add_row("✅ Successful Updates", str(self.total_success), f"{success_pct:.1f}%")
        summary.add_row("❌ Failed Updates", str(self.total_failed), f"{failed_pct:.1f}%")
        summary.add_row("⏭️  Skipped (Inactive)", str(self.total_skipped_inactive), "N/A")
        summary.add_row("🕒 Skipped (Recently Updated)", str(self.total_skipped_recent), "N/A")
        summary.add_row("", "", "")
        summary.add_row("[bold]📊 TOTAL PROCESSED[/bold]", f"[bold]{self.total_processed}[/bold]", "")
        
        console.print(summary)
        console.print("\n")
        
        # Platform breakdown
        platform_summary = Table(title="📱 Platform-wise Breakdown", box=box.ROUNDED,
                                show_header=True, header_style="bold blue")
        platform_summary.add_column("Platform", style="yellow", width=20)
        platform_summary.add_column("Success", style="green", width=12, justify="right")
        platform_summary.add_column("Failed", style="red", width=12, justify="right")
        platform_summary.add_column("Total", style="cyan", width=12, justify="right")
        platform_summary.add_column("Success Rate", style="magenta", width=15, justify="right")
        
        insta_total = self.instagram_success + self.instagram_failed
        insta_rate = (self.instagram_success / insta_total * 100) if insta_total > 0 else 0
        tiktok_total = self.tiktok_success + self.tiktok_failed
        tiktok_rate = (self.tiktok_success / tiktok_total * 100) if tiktok_total > 0 else 0
        
        platform_summary.add_row("Instagram", str(self.instagram_success), str(self.instagram_failed),
                                str(insta_total), f"{insta_rate:.1f}%")
        platform_summary.add_row("TikTok", str(self.tiktok_success), str(self.tiktok_failed),
                                str(tiktok_total), f"{tiktok_rate:.1f}%")
        
        console.print(platform_summary)
        console.print("\n")
        
        # Time statistics
        time_panel = Panel(
            f"⏱️  Total Time: [bold cyan]{self.get_elapsed_time()}[/bold cyan]\n"
            f"⚡ Average Time per Creator: [bold yellow]{(time.time() - self.start_time) / max(self.total_processed, 1):.2f}s[/bold yellow]",
            title="[bold]⏰ Time Statistics[/bold]",
            border_style="green"
        )
        console.print(time_panel)
        
        # Show recent errors if any
        if self.errors:
            console.print("\n")
            error_panel = Panel(
                "\n".join(self.errors[-10:]),  # Show last 10 errors
                title=f"[bold red]⚠️  Recent Errors ({len(self.errors)} total)[/bold red]",
                border_style="red"
            )
            console.print(error_panel)
        
        console.print("\n")
        console.rule("[bold green]🎉 All Done! 🎉[/bold green]", style="green")
        console.print("\n")

# ==============================================================================
# --- HELPER FUNCTIONS (FROM BOTH SCRIPTS) ---
# ==============================================================================

def is_creator_active(recent_posts, days_threshold=45):
    """
    Check if a creator has posted in the last N days.
    
    Args:
        recent_posts: List of post dictionaries with 'created_at' timestamps
        days_threshold: Number of days to check (default: 45)
    
    Returns:
        bool: True if creator has posted within the threshold, False otherwise
    """
    if not recent_posts:
        return False
    
    # Get the most recent post date
    valid_dates = []
    for post in recent_posts:
        if post.get('created_at'):
            try:
                # Parse the ISO format timestamp
                post_date = datetime.fromisoformat(post['created_at'].replace('Z', '+00:00'))
                valid_dates.append(post_date)
            except (ValueError, TypeError):
                continue
    
    if not valid_dates:
        return False
    
    # Get the most recent post date
    most_recent_post = max(valid_dates)
    current_time = datetime.now(most_recent_post.tzinfo) if most_recent_post.tzinfo else datetime.now()
    
    # Calculate the difference
    days_since_last_post = (current_time - most_recent_post).days
    
    print(f"📅 Most recent post: {most_recent_post.strftime('%Y-%m-%d')} ({days_since_last_post} days ago)")
    
    return days_since_last_post <= days_threshold

def convert_heic_bytes_to_jpg(heic_bytes: bytes) -> bytes:
    """Convert HEIC image bytes to JPEG using pillow-heif."""
    heif_file = pillow_heif.read_heif(io.BytesIO(heic_bytes))
    image = Image.frombytes(heif_file.mode, heif_file.size, heif_file.data)
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()

def download_file(url: str) -> bytes:
    """Download file from URL and return its content as bytes. Converts .heic to .jpg if needed."""
    try:
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "heic" in content_type or url.lower().endswith(".heic"):
            print(f"Converting HEIC image to JPEG: {url}")
            return convert_heic_bytes_to_jpg(response.content)
        return response.content
    except requests.RequestException as e:
        print(f"Error downloading {url}: {e}")
        return None
    except Exception as e:
        print(f"Error processing file {url}: {e}")
        return None

def upload_to_supabase_storage(bucket: str, path: str, file_content: bytes, content_type: str = None) -> str:
    """Upload file to Supabase storage and return public URL (aligned with TikTokScraper)."""
    try:
        # Ensure path is a string
        upload_path = str(path)
        # Direct byte upload with file_options like in TikTokScraper
        supabase.storage.from_(bucket).upload(
            path=upload_path,
            file=file_content,
            file_options={"content-type": content_type} if content_type else {}
        )
        return supabase.storage.from_(bucket).get_public_url(upload_path)
    except Exception as e:
        print(f"Error uploading to Supabase storage: {e}")
        return None

def get_file_extension_and_type(url: str) -> tuple:
    """Extract file extension and content type from URL."""
    parsed = urlparse(url)
    path = parsed.path
    ext = os.path.splitext(path)[1]
    if not ext:
        ext = '.mp4' if 'video' in path.lower() else '.jpg'
    content_type, _ = mimetypes.guess_type(url)
    if not content_type:
        content_type = 'video/mp4' if ext == '.mp4' else 'image/jpeg'
    return ext, content_type

# def clean_handle(handle: str) -> str:
#     """Clean the handle to be used as a folder name."""
#     return handle.replace('/', '_').replace('\\', '_').strip()

def clean_handle(handle: str) -> str:
    """Clean the handle to be used as a folder name."""
    # Replace any character that is not a letter, number, underscore, or hyphen
    if not isinstance(handle, str):
        return ""
    # Remove leading/trailing whitespace
    handle = handle.strip()
    # Replace common invalid filesystem characters with an underscore
    handle = re.sub(r'[\\/*?:"<>|]', '_', handle)
    return handle



def insert_sponsored_posts(creator_id: str, creator_handle: str, recent_posts: list):
    """Insert sponsored posts into the sponsored_posts table using AI-enhanced detection, avoiding duplicates.
    Also updates the no_of_sponsored column in the healthwellness table with the total count."""
    
    # First, fetch existing sponsored posts for this creator to avoid duplicates
    try:
        existing_posts_response = supabase.table("sponsored_posts").select("media_urls, caption").eq("creator_id", creator_id).execute()
        existing_posts = existing_posts_response.data if existing_posts_response.data else []
        
        # Create a set of unique identifiers using media URLs (most reliable) and caption as backup
        existing_urls = set()
        existing_captions = set()
        
        for existing in existing_posts:
            media_urls = existing.get("media_urls", [])
            caption = existing.get("caption", "")
            
            # Add media URLs to the set (primary identifier)
            if media_urls:
                if isinstance(media_urls, list):
                    for url in media_urls:
                        if url:
                            existing_urls.add(url.strip())
                elif isinstance(media_urls, str):
                    existing_urls.add(media_urls.strip())
            
            # Add caption as secondary identifier
            if caption:
                existing_captions.add(caption.strip())
        
        print(f"📋 Found {len(existing_posts)} existing sponsored posts for {creator_handle} ({len(existing_urls)} unique URLs)")
    except Exception as e:
        print(f"⚠️ Error fetching existing sponsored posts: {e}. Will attempt to insert new posts.")
        existing_urls = set()
        existing_captions = set()
        existing_posts = []
    
    sponsored_posts_data = []
    skipped_count = 0
    
    for post in recent_posts:
        # Use the AI-enhanced partnership detection result
        if post.get("is_paid_partnership", False):
            caption = (post.get("caption", "") or "").strip()
            created_at = post.get("created_at")
            
            # Get essential data
            likes = post.get("likes", 0) or 0
            comments = post.get("comments", 0) or 0
            brand_tags = post.get("brand_tags", [])
            partnership_brand = brand_tags[0] if brand_tags else None
            
            # Construct Instagram/TikTok URL for sponsored posts
            post_code = post.get("post_code")
            post_link = post.get("post_link")
            
            if post_code:
                # Instagram post
                media_urls = [f"https://www.instagram.com/p/{post_code}/"]
            elif post_link:
                # TikTok or already has a link
                media_urls = [post_link]
            else:
                media_urls = []
            
            # Check if this post already exists by URL (most reliable)
            is_duplicate = False
            for url in media_urls:
                if url and url.strip() in existing_urls:
                    is_duplicate = True
                    print(f"🔄 Skipping duplicate post (URL match): {url[:50]}...")
                    break
            
            # If no URL match, check by caption (backup check)
            if not is_duplicate and caption and caption in existing_captions:
                is_duplicate = True
                print(f"🔄 Skipping duplicate post (caption match): {caption[:50]}...")
            
            if is_duplicate:
                skipped_count += 1
                continue
            
            sponsored_post = {
                "creator_id": creator_id,
                "creator_handle": creator_handle,
                "caption": caption,
                "likes_count": likes,
                "comments_count": comments,
                "brand_tags": brand_tags,
                "partnership_brand": partnership_brand,
                "media_urls": media_urls,
                "created_at": created_at
            }
            
            sponsored_posts_data.append(sponsored_post)
    
    # Insert only new sponsored posts
    if sponsored_posts_data:
        try:
            supabase.table("sponsored_posts").insert(sponsored_posts_data).execute()
            print(f"✅ Inserted {len(sponsored_posts_data)} new AI-detected sponsored posts for creator {creator_handle}")
            if skipped_count > 0:
                print(f"ℹ️ Skipped {skipped_count} duplicate sponsored posts")
        except Exception as e:
            print(f"❌ Error inserting sponsored posts for {creator_handle}: {e}")
    else:
        if skipped_count > 0:
            print(f"ℹ️ No new sponsored posts to insert for creator {creator_handle} ({skipped_count} already exist)")
        else:
            print(f"ℹ️ No sponsored posts found for creator {creator_handle} (using AI detection)")
    
    # Calculate total sponsored posts (existing + newly inserted)
    total_sponsored_posts = len(existing_posts) + len(sponsored_posts_data)
    
    # Update the no_of_sponsored column in the healthwellness table
    try:
        supabase.table("healthwellness").update({"no_of_sponsored": total_sponsored_posts}).eq("id", creator_id).execute()
        print(f"📊 Updated no_of_sponsored to {total_sponsored_posts} for creator {creator_handle} (existing: {len(existing_posts)}, new: {len(sponsored_posts_data)})")
    except Exception as e:
        print(f"❌ Error updating no_of_sponsored for {creator_handle}: {e}")

def delete_inactive_creator(handle: str):
    """
    Delete a creator from the database if they haven't posted in a long time.
    """
    print(f"\n🔄 Checking for inactive creator: {handle}")
    try:
        # Fetch the creator's data
        response = supabase.table("healthwellness").select("*").eq("handle", handle).execute()
        if response.data:
            creator_data = response.data[0]
            print(f"Found creator: {handle}")
            
            # Check if the creator has any posts
            recent_posts_data = supabase.table("healthwellness").select("recent_post_1").eq("handle", handle).execute()
            if recent_posts_data.data and recent_posts_data.data[0].get("recent_post_1"):
                print(f"⚠️ Creator {handle} has recent posts. Skipping deletion.")
                return
            
            # Delete the creator's data
            supabase.table("healthwellness").delete().eq("handle", handle).execute()
            print(f"✅ Deleted inactive creator: {handle}")
        else:
            print(f"ℹ️ Creator {handle} not found in database.")
    except Exception as e:
        print(f"⚠️ Error deleting inactive creator {handle}: {e}")

def extract_hashtags(text):
    if not isinstance(text, str):
        return []
    return re.findall(r"#\w+", text)

def extract_emails(text):
    if not isinstance(text, str):
        return []
    return re.findall(r"\b[\w\.-]+@[\w\.-]+\.\w{2,4}\b", text)

def safe_get(data, keys, default=None):
    """Safely get nested dictionary values"""
    if not isinstance(data, dict):
        return default
    current = data
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current

def calculate_engagement_rate(likes, comments, followers):
    """Calculate engagement rate percentage"""
    if followers == 0:
        return 0.0
    return round(((likes + comments) / followers) * 100, 2)

def get_median(arr):
    """Calculate median of an array"""
    if not arr:
        return 0
    sorted_arr = sorted(arr)
    n = len(sorted_arr)
    mid = n // 2
    return sorted_arr[mid] if n % 2 == 1 else (sorted_arr[mid - 1] + sorted_arr[mid]) / 2

def get_standard_deviation(arr):
    """Calculate standard deviation of an array"""
    if not arr or len(arr) == 0:
        return 0
    mean = sum(arr) / len(arr)
    squared_diffs = [(x - mean) ** 2 for x in arr]
    avg_squared_diff = sum(squared_diffs) / len(arr)
    return (avg_squared_diff ** 0.5)

def calculate_buzz_score(views_now, followers_now, followers_last_week, avg_likes_now, avg_likes_last_week, avg_comments_now, avg_comments_last_week, median_views_last_week):
    """
    Calculate buzz score based on growth, engagement, and consistency metrics.
    
    Args:
        views_now: List of view counts for recent posts
        followers_now: Current follower count
        followers_last_week: Previous week's follower count
        avg_likes_now: Current average likes
        avg_likes_last_week: Previous week's average likes
        avg_comments_now: Current average comments
        avg_comments_last_week: Previous week's average comments
        median_views_last_week: Previous week's median views
    
    Returns:
        dict: Contains buzz_score, growth_score, engagement_score, consistency_score
    """
    if not views_now or len(views_now) == 0:
        return {
            "buzz_score": 0,
            "growth_score": 0,
            "engagement_score": 0,
            "consistency_score": 0
        }
    
    # Calculate current metrics
    median_views_now = get_median(views_now)
    std_dev_views = get_standard_deviation(views_now)
    
    # Ensure we have valid data for calculations
    if median_views_last_week == 0:
        median_views_last_week = median_views_now
    if followers_last_week == 0:
        followers_last_week = followers_now
    if avg_likes_last_week == 0:
        avg_likes_last_week = avg_likes_now
    if avg_comments_last_week == 0:
        avg_comments_last_week = avg_comments_now
    
    # ------------------------------
    # 1. Growth Score
    # ------------------------------
    view_growth = (median_views_now - median_views_last_week) / median_views_last_week if median_views_last_week > 0 else 0
    follower_growth = (followers_now - followers_last_week) / followers_last_week if followers_last_week > 0 else 0
    likes_growth = (avg_likes_now - avg_likes_last_week) / avg_likes_last_week if avg_likes_last_week > 0 else 0
    comments_growth = (avg_comments_now - avg_comments_last_week) / avg_comments_last_week if avg_comments_last_week > 0 else 0
    
    average_growth = (view_growth * 0.35) + (follower_growth * 0.35) + (likes_growth * 0.15) + (comments_growth * 0.15)
    
    growth_score = 0
    if average_growth >= 0.4:
        growth_score = 100
    elif average_growth >= 0.2:
        growth_score = 80
    elif average_growth >= 0.05:
        growth_score = 60
    elif average_growth >= 0.0:
        growth_score = 45
    else:
        growth_score = 30
    
    # ------------------------------
    # 2. Engagement Score
    # ------------------------------
    engagement_rate = (avg_likes_now + avg_comments_now) / followers_now if followers_now > 0 else 0
    comment_like_ratio = avg_comments_now / avg_likes_now if avg_likes_now > 0 else 0
    
    engagement_score = 0
    if engagement_rate >= 0.06:
        engagement_score = 100
    elif engagement_rate >= 0.04:
        engagement_score = 80
    elif engagement_rate >= 0.02:
        engagement_score = 60
    elif engagement_rate >= 0.01:
        engagement_score = 40
    else:
        engagement_score = 25
    
    if comment_like_ratio >= 0.10:
        engagement_score += 5
    if engagement_score > 100:
        engagement_score = 100
    
    # ------------------------------
    # 3. Consistency Score
    # ------------------------------
    volatility_ratio = std_dev_views / median_views_now if median_views_now > 0 else 1
    
    base_consistency_score = 0
    if volatility_ratio <= 0.4:
        base_consistency_score = 100
    elif volatility_ratio <= 0.6:
        base_consistency_score = 80
    elif volatility_ratio <= 0.8:
        base_consistency_score = 60
    else:
        base_consistency_score = 40
    
    viral_threshold = max(2 * median_views_now, 1.5 * followers_now)
    viral_posts = len([v for v in views_now if v > viral_threshold])
    
    bonus = 0
    if viral_posts >= 2 and viral_posts < 4:
        bonus = 10
    elif viral_posts >= 4:
        bonus = 15
    
    consistency_score = base_consistency_score + bonus
    if consistency_score > 100:
        consistency_score = 100
    
    # ------------------------------
    # Final Buzz Score
    # ------------------------------
    buzz_score = (growth_score * 0.45) + (engagement_score * 0.35) + (consistency_score * 0.20)
    
    return {
        "buzz_score": int(round(buzz_score, 0)),  # Convert to integer for database compatibility
        "growth_score": growth_score,
        "engagement_score": engagement_score,
        "consistency_score": consistency_score
    }


# ==============================================================================
# --- HISTORICAL DATA TRACKING ---
# ==============================================================================

def store_historical_snapshot(creator_id: str, handle: str, platform: str, existing_data: dict, new_metrics: dict, buzz_score_data: dict = None):
    """
    Store a historical snapshot of creator metrics by appending to existing row or creating new one.
    
    ONE ROW PER CREATOR approach:
    - If creator doesn't exist in table: create new row with metrics as array containing first snapshot
    - If creator exists: append new snapshot to existing metrics array
    
    Args:
        creator_id: UUID of the creator
        handle: Creator's handle/username
        platform: Platform (Instagram or TikTok)
        existing_data: Current data from healthwellness table (before update)
        new_metrics: Newly calculated metrics and changes
        buzz_score_data: Dictionary containing buzz_score, growth_score, engagement_score, consistency_score
    """
    try:
        # Build comprehensive metrics snapshot object
        snapshot = {
            "scraped_at": datetime.now().isoformat(),
            
            # Current metrics snapshot (what existed before this scrape)
            "followers_count": existing_data.get('followers_count', 0),
            "average_likes": existing_data.get('average_likes', {"avg_value": 0, "hidden_likes_count": 0}),
            "average_comments": existing_data.get('average_comments', 0),
            "average_views": existing_data.get('average_views', 0),
            "engagement_rate": float(existing_data.get('engagement_rate', 0.0)),
            
            # Buzz score components - use actual calculated values
            "buzz_score": buzz_score_data.get('buzz_score', 0) if buzz_score_data else existing_data.get('buzz_score', 0),
            "growth_score": buzz_score_data.get('growth_score', 0) if buzz_score_data else 0,
            "engagement_score": buzz_score_data.get('engagement_score', 0) if buzz_score_data else 0,
            "consistency_score": buzz_score_data.get('consistency_score', 0) if buzz_score_data else 0,
            
            # Context data
            "hashtags": existing_data.get('hashtags', []),
            "past_ad_placements": existing_data.get('past_ad_placements', []),
            "brand_tags": existing_data.get('brand_tags', ''),
            
            # Changes calculated in this scrape
            "changes": {
                "followers_change": new_metrics.get('followers_change', 0),
                "followers_change_type": new_metrics.get('followers_change_type', 'zero'),
                "average_likes_change": new_metrics.get('average_likes_change', 0),
                "average_likes_change_type": new_metrics.get('average_likes_change_type', 'zero'),
                "average_comments_change": new_metrics.get('average_comments_change', 0),
                "average_comments_change_type": new_metrics.get('average_comments_change_type', 'zero'),
                "average_views_change": new_metrics.get('average_views_change', 0),
                "average_views_change_type": new_metrics.get('average_views_change_type', 'zero'),
                "engagement_rate_change": new_metrics.get('engagement_rate_change', 0),
                "engagement_rate_change_type": new_metrics.get('engagement_rate_change_type', 'zero')
            }
        }
        
        # Check if creator already exists in history table
        existing_history = supabase.table("creator_metrics_history")\
            .select("id, metrics")\
            .eq("creator_id", creator_id)\
            .execute()
        
        if existing_history.data and len(existing_history.data) > 0:
            # Creator exists - append new snapshot to metrics array
            history_record = existing_history.data[0]
            existing_metrics = history_record.get('metrics', [])
            
            # Ensure it's a list
            if not isinstance(existing_metrics, list):
                existing_metrics = []
            
            # Append new snapshot
            existing_metrics.append(snapshot)
            
            # Update the record with appended metrics
            update_response = supabase.table("creator_metrics_history")\
                .update({
                    "metrics": existing_metrics,
                    "updated_at": datetime.now().isoformat(),
                    "handle": handle,  # Update handle in case it changed
                    "platform": platform
                })\
                .eq("creator_id", creator_id)\
                .execute()
            
            if hasattr(update_response, 'error') and update_response.error:
                print(f"⚠️ Error appending to historical snapshot: {update_response.error}")
            else:
                print(f"📊 Historical snapshot appended for @{handle} (total snapshots: {len(existing_metrics)})")
        
        else:
            # Creator doesn't exist - create new row with metrics as array containing first snapshot
            new_record = {
                "creator_id": creator_id,
                "handle": handle,
                "platform": platform,
                "created_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat(),
                "metrics": [snapshot]  # Initialize as array with first snapshot
            }
            
            insert_response = supabase.table("creator_metrics_history").insert(new_record).execute()
            
            if hasattr(insert_response, 'error') and insert_response.error:
                print(f"⚠️ Error creating historical record: {insert_response.error}")
            else:
                print(f"📊 Historical record created for @{handle} (first snapshot)")
        
    except Exception as e:
        print(f"⚠️ Exception while storing historical snapshot for @{handle}: {e}")
        traceback.print_exc()


# ==============================================================================
# --- MEDIA PROCESSING FUNCTION (COMMON) ---
# ==============================================================================

async def process_creator_media(creator_id: str, handle: str, creator_data: dict):
    """Process media for a single creator. This function is used by both scrapers."""
    clean_handle_name = clean_handle(handle)
    storage_folder = f"{clean_handle_name}/"
    updates = {}
    processed_media = 0

    # Ensure bucket exists
    try:
        supabase.storage.get_bucket(BUCKET_NAME)
    except Exception:
        print(f"Bucket '{BUCKET_NAME}' not found. Creating it...")
        supabase.storage.create_bucket(BUCKET_NAME, {"public": True})

    # Process profile image
    if creator_data.get("profile_image_url"):
        profile_ext, profile_content_type = get_file_extension_and_type(creator_data["profile_image_url"])
        profile_storage_path = f"{storage_folder}profile{profile_ext}"
        
        try:
            existing_files = supabase.storage.from_(BUCKET_NAME).list(storage_folder)
            profile_exists = any(f['name'] == f"profile{profile_ext}" for f in existing_files)
        except Exception as e:
            print(f"⚠️ Error checking existing profile image: {e}")
            profile_exists = False
        
        if not profile_exists:
            profile_content = download_file(creator_data["profile_image_url"])
            if profile_content:
                new_url = upload_to_supabase_storage(BUCKET_NAME, profile_storage_path, profile_content, profile_content_type)
                if new_url:
                    updates["profile_image_url"] = new_url

    # Process recent posts
    for i in range(1, MAX_RECENT_POSTS + 1):
        post_key = f"recent_post_{i}"
        if processed_media >= MAX_RECENT_POSTS:
            break
        post = creator_data.get(post_key)
        if not post or not isinstance(post, dict):
            continue

        post = post.copy()
        # The key for media might be "media_urls" (Insta) or "video_url" (TikTok)
        media_urls = post.get("media_urls") or post.get("video_url")

        if not media_urls:
            continue
        if isinstance(media_urls, str):
            media_urls = [media_urls]
        if not isinstance(media_urls, list):
            continue

        new_media_urls = []
        for media_url in media_urls:
            if processed_media >= MAX_RECENT_POSTS:
                break
            if not (media_url and isinstance(media_url, str) and media_url.startswith("http")):
                continue

            ext, content_type = get_file_extension_and_type(media_url)
            media_storage_path = f"{storage_folder}media_{processed_media + 1}{ext}"
            file_content = download_file(media_url)
            if file_content:
                new_url = upload_to_supabase_storage(BUCKET_NAME, media_storage_path, file_content, content_type)
                if new_url:
                    new_media_urls.append(new_url)
                    processed_media += 1

        if new_media_urls:
            # Update the correct key based on platform
            if "media_urls" in post:
                post["media_urls"] = new_media_urls
            elif "video_url" in post:
                # Keep as a single string if only one URL was processed
                post["video_url"] = new_media_urls[0] if len(new_media_urls) == 1 else new_media_urls
            updates[post_key] = post

    if updates:
        supabase.table("healthwellness").update(updates).eq("id", creator_id).execute()
        print(f"✅ Updated {processed_media} media URLs for creator {handle}")

async def process_sponsored_posts_media(creator_id: str, handle: str, recent_posts: list):
    """Process sponsored posts and construct Instagram/TikTok URLs instead of downloading media."""
    sponsored_updates = []

    print(f"🎯 Processing sponsored posts for {handle}...")
    
    for post in recent_posts:
        if not post.get("is_paid_partnership", False):
            continue
            
        # Check if this is an Instagram post (has post_code) or TikTok post (has post_link)
        post_code = post.get("post_code")
        post_link = post.get("post_link")
        
        if post_code:
            # Construct Instagram URL
            post_url = f"https://www.instagram.com/p/{post_code}/"
            print(f"🔗 Constructed Instagram URL for sponsored post: {post_url}")
        elif post_link:
            # Use TikTok post link (already constructed with aweme_id)
            post_url = post_link
            print(f"🔗 Using TikTok URL for sponsored post: {post_url}")
        else:
            print(f"⚠️ No post code or post link found for sponsored post, skipping...")
            continue
        
        # Update the sponsored post with the constructed URL
        sponsored_updates.append({
            "creator_id": creator_id,
            "creator_handle": handle,
            "media_urls": [post_url],  # Use constructed URL (Instagram or TikTok)
            "caption": post.get("caption", ""),
            "created_at": post.get("created_at")
        })
    
    # Update sponsored posts in database with URLs
    if sponsored_updates:
        try:
            for update in sponsored_updates:
                supabase.table("sponsored_posts").update({
                    "media_urls": update["media_urls"]
                }).eq("creator_id", creator_id).eq("creator_handle", handle).eq("caption", update["caption"]).execute()
            
            print(f"✅ Updated {len(sponsored_updates)} sponsored posts with post URLs for {handle}")
        except Exception as e:
            print(f"❌ Error updating sponsored posts URLs for {handle}: {e}")
    else:
        print(f"ℹ️ No sponsored posts to process for {handle}")


# ==============================================================================
# --- INSTAGRAM SCRAPER LOGIC (UNCHANGED) ---
# ==============================================================================


# --- Niche Definitions ---
PRESET_HEALTH_WELLNESS_NICHES = [
    "Fitness & Exercise",
    "Nutrition & Diet",
    "Mental Health & Wellness",
    "Yoga & Mindfulness",
    "Health Coaching",
    "Wellness Lifestyle",
    "Holistic Health",
    "Athlete",
    "General Health & Wellness",
    "Non-Health & Wellness"
]


def predict_secondary_niche(all_hashtags, bio, all_tagged_users):
    """Predict secondary health and wellness niche using Gemini AI."""
    print("🔮 Predicting secondary health and wellness niche...")
    unique_hashtags = list(set(all_hashtags))
    unique_tagged_users = list(set(all_tagged_users))
    
    prompt = f"""
    You are an AI system that classifies Instagram accounts based on their health and wellness content.
    
    Your task is to predict the **most appropriate** niche for the user within the health and wellness space.
    Analyze the following:
    1. Bio content
    2. All hashtags used
    3. All users/brands tagged in posts

    Choose **one niche** from the list below that best describes this user:
    {PRESET_HEALTH_WELLNESS_NICHES}

    BIO: "{bio}"
    HASHTAGS: {unique_hashtags}
    TAGGED USERS: {unique_tagged_users}

    Instructions:
    - Only return ONE niche from the preset list (exact wording).
    - Choose based on the dominant pattern.
    - If health/wellness-related but no clear match, return "General Health & Wellness".
    - If not health/wellness-related at all, return "Non-Health & Wellness".
    """

    try:
        response = gemini_model.generate_content(prompt)
        niche = response.text.strip()
        print(f"✅ Predicted health and wellness niche: {niche}")
        return niche if niche in PRESET_HEALTH_WELLNESS_NICHES else "General Health & Wellness"
    except Exception as e:
        print(f"⚠️ Niche prediction failed: {str(e)}")
        return "General Health & Wellness"

# --- AI Helper Functions ---
# def is_health_wellness_influencer(bio: str, all_captions: list = [], all_hashtags: list = [], username: str = "") -> bool:
#     """Uses Gemini AI to decide if a user is a health and wellness influencer with two-tier validation."""
#     print("🧠 Determining if user is a health and wellness influencer...")

#     # First tier: Check username and bio only
#     print("🔍 Tier 1: Analyzing username and bio...")
#     tier1_prompt = f"""
#     You are an AI that classifies social media users. Analyze the following Instagram username and bio to determine if the user is likely a **health and wellness influencer**.

#     CRITERIA:
#     - If they mention fitness, nutrition, mental health, wellness, healthy lifestyle, workout, diet, mindfulness, meditation, yoga, personal training, health coaching, or wellness-related topics — classify as a health and wellness influencer.
#     - Only use the username and bio for this decision.
#     - Be confident in your assessment. If it's clearly a health/wellness account, respond "Yes". If it's clearly not, respond "No". If uncertain, respond "Uncertain".

#     Respond with ONLY one word: "Yes", "No", or "Uncertain".

#     USERNAME: {username}
#     BIO: {bio}
#     """

#     try:
#         tier1_response = gemini_model.generate_content(tier1_prompt)
#         tier1_answer = tier1_response.text.strip().lower()
        
#         if "yes" in tier1_answer:
#             print(f"✅ Tier 1 result: CLEARLY Health & Wellness Influencer (based on username/bio)")
#             return True
#         else:
#             # Proceed to Tier 2 for both "No" and "Uncertain" cases
#             if "no" in tier1_answer:
#                 print(f"❌ Tier 1 result: Not Health & Wellness Influencer (based on username/bio) - Proceeding to Tier 2 for additional validation")
#             else:
#                 print(f"❓ Tier 1 result: UNCERTAIN (based on username/bio) - Proceeding to Tier 2 analysis")
            
#             # Second tier: Check captions and hashtags for additional validation
#             print("🔍 Tier 2: Analyzing post captions and hashtags for additional validation...")
            
#             # Prepare captions text
#             captions_text = "\n".join([f"Post {i+1}: {caption}" for i, caption in enumerate(all_captions[:5])]) if all_captions else "No post captions available"
            
#             # Prepare hashtags text
#             hashtags_text = ", ".join(all_hashtags[:20]) if all_hashtags else "No hashtags available"

#             tier2_prompt = f"""
#             You are an AI that classifies social media users. The username and bio analysis suggested this user is NOT a health and wellness influencer, but we need additional validation by analyzing their post captions and hashtags.

#     CRITERIA:
#             - If they mention fitness, nutrition, mental health, wellness, healthy lifestyle, workout, diet, mindfulness, meditation, yoga, personal training, health coaching, or wellness-related topics — classify as a health and wellness influencer.
#             - Look for consistent patterns in their post content and hashtags.
#             - Consider the overall theme and focus of their content.
#             - Be thorough in your analysis as this is a secondary validation step.

#     Respond with ONLY one word: "Yes" or "No".

#     USERNAME: {username}
#     BIO: {bio}
            
#             RECENT POST CAPTIONS:
#             {captions_text}
            
#             HASHTAGS USED:
#             {hashtags_text}
#             """

#             tier2_response = gemini_model.generate_content(tier2_prompt)
#             tier2_answer = tier2_response.text.strip().lower()
#             decision = "yes" in tier2_answer
#             print(f"🤖 Tier 2 result: {'Health & Wellness Influencer' if decision else 'Not a Health & Wellness Influencer'} (based on captions/hashtags)")
#         return decision
            
#     except Exception as e:
#         print(f"⚠️ Error determining influencer type: {e}")
#         return False


# --- AI Helper Functions ---

import re # Make sure 're' is imported at the top of your file

def is_health_wellness_influencer(bio: str, all_captions: list = [], all_hashtags: list = [], username: str = "", category: str = "") -> bool:
    """
    Uses a highly inclusive prompt to classify users if they have ANY content
    related to health and wellness.
    """
    print(f"🧠 Validating @{username} with inclusive criteria...")

    # Prepare context strings
    captions_text = "\n".join([f"- {caption}" for caption in all_captions[:5]]) if all_captions else "No captions provided."
    hashtags_text = ", ".join(list(set(all_hashtags))[:20]) if all_hashtags else "No hashtags provided."
    category_text = category if category else "No category provided."
    bio_text = bio if bio else "No bio provided."

    prompt = f"""
    You are an AI analyst classifying social media influencers. Your task is to determine if a user creates ANY content in the health and wellness space.

    **Instructions:**
    1.  First, provide a 'Reasoning' where you analyze all the user's content.
    2.  Then, provide a final 'Decision' of "Yes" or "No" based on the critical guideline below.

    **CRITICAL GUIDELINE (Follow this strictly):**
    -   If you find **even one clear indicator** of health and wellness content, the Decision **MUST be "Yes"**.
    -   A positive indicator can be their profile category (e.g., "Fitness Model"), a keyword in their bio (e.g., "Athlete"), or even a **single post** about a workout, a protein product, a gym event, supplements, or nutrition.
    -   **Do not** disqualify a user if they also post about other topics (like unhealthy food, fashion, or travel). The presence of *any* qualifying health-related content is sufficient for a "Yes" decision. Your job is to be inclusive.

    **USER DATA:**
    - **Username:** "{username}"
    - **Profile Category:** "{category_text}"
    - **Bio:** "{bio_text}"
    - **Recent Post Captions:**
    {captions_text}
    - **Common Hashtags:** {hashtags_text}

    **OUTPUT FORMAT (Required):**
    Reasoning: [Your analysis, acknowledging all content types but highlighting the specific health-related indicator that justifies the 'Yes' decision according to the guideline.]
    Decision: [Yes or No]
    """

    try:
        response = gemini_model.generate_content(prompt)
        full_response_text = response.text.strip()

        # Print the full AI response for debugging
        print(f"--- AI Analysis for @{username} ---\n{full_response_text}\n--------------------")

        # Parse the decision from the structured output
        decision_match = re.search(r"Decision:\s*(Yes|No)", full_response_text, re.IGNORECASE)
        
        if decision_match:
            decision = decision_match.group(1).lower()
            is_influencer = (decision == "yes")
            print(f"🤖 AI Final Decision: {'Health & Wellness Influencer' if is_influencer else 'Not a Health & Wellness Influencer'}")
            return is_influencer
        else:
            print("⚠️ AI did not follow the specified format. Checking for keywords.")
            # Fallback for safety
            if "decision: yes" in full_response_text.lower():
                 print("🤖 AI Final Decision (Fallback): Health & Wellness Influencer")
                 return True
            return False

    except Exception as e:
        print(f"⚠️ Error during influencer type validation: {e}")
        return False


def predict_freeform_location_instagram(all_captions, bio, all_locations):
    print("🌍 Predicting location for Instagram...")
    location_text = "\n".join([f"- {loc['name']} (Address: {loc.get('address', 'N/A')}, City: {loc.get('city', 'N/A')}" for loc in all_locations if loc is not None]) if all_locations else "No location tags in posts"
    combined_captions = "\n".join([f"Post {i+1}: {caption}" for i, caption in enumerate(all_captions)])
    prompt = f"""
        You are an AI agent that specializes in user profiling. Based on the following Instagram bio,
        all post captions, and location tags from their posts, predict the most likely location
        (city and country) where the user is based. Be specific and follow the priority order below:
        PRIORITY ORDER:
        1. Highest priority: Location explicitly mentioned in the BIO.
        2. If not found in bio, use LOCATION TAGS from posts (most frequent or recent).
        3. If not found in location tags, use cues from POST CAPTIONS (e.g., place names, cultural references).
        4. If no location is clearly identifiable, return "Global".
        BIO:
        {bio}
        ALL POST CAPTIONS:
        {combined_captions}
        LOCATION TAGS FROM POSTS:
        {location_text}
        Return ONLY the most relevant location in "City, Country" format. No explanations.
        Example: "Paris, France" or "Global" if uncertain.
    """
    try:
        response = gemini_model.generate_content(prompt)
        location = response.text.strip()
        print(f"✅ Predicted location: {location}")
        return location
    except Exception as e:
        print(f"⚠️ Location prediction failed: {str(e)}")
        return None

def get_bio_urls(user_data):
    bio_urls = []
    if user_data.get("bio_links"):
        for link in user_data["bio_links"]:
            if link.get("url"):
                bio_urls.append(link["url"])
    if user_data.get("external_url"):
        bio_urls.append(user_data["external_url"])
    return bio_urls


def predict_freeform_location_tiktok(all_captions, bio, region):
    """Predicts location for a TikTok user using Gemini AI."""
    print("🌍 Predicting location for TikTok...")
    
    # Combine the first few captions to provide context to the AI
    combined_captions = "\n".join(all_captions[:5])
    
    prompt = f"""
    You are an AI that profiles social media users. Predict the most likely location 
    (City, Country) for the user based on the data below.

    Follow this priority:
    1.  The user's self-selected Profile Region (highest priority).
    2.  Any location mentioned in their Bio.
    3.  Hints from their recent Post Captions.
    4.  If no location can be determined, return "Global".

    DATA:
    - Profile Region: "{region}"
    - Bio: "{bio}"
    - Post Captions: "{combined_captions}"

    RESPONSE FORMAT:
    Return ONLY the location (e.g., "Dubai, UAE" or "Global"). Do not add any explanation.
    """
    try:
        response = gemini_model.generate_content(prompt)
        return response.text.strip()
    except Exception as e:
        print(f"⚠️ Location prediction failed: {str(e)}")
        return "Global"

def detect_brand_partnership_gemini(caption, hashtags, brand_tags, platform="Instagram"):
    """Use Gemini AI to detect if a post is a brand partnership based on content analysis."""
    print("🤖 Analyzing post for brand partnership using Gemini AI...")
    
    # Prepare hashtags and brand tags as strings
    hashtags_text = ", ".join(hashtags) if hashtags else "None"
    brand_tags_text = ", ".join(brand_tags) if brand_tags else "None"
    
    # Step 1: First check if any tagged profiles are brands
    if brand_tags:
        print("🔍 Step 1: Checking if tagged profiles are brands...")
        brand_check_prompt = f"""
        You are an AI that identifies brand accounts on social media platforms.
        
        Analyze the following tagged usernames to determine if they belong to brands or businesses:
        
        TAGGED USERNAMES: {brand_tags_text}
        
        Consider these indicators of brand accounts:
        - Company names or brand names
        - Business-related usernames
        - Product or service names
        - Commercial entities
        - Organizations or corporations
        
        Respond with ONLY one word: "Yes" if any of the tagged usernames appear to be brands, or "No" if none appear to be brands.
        """
        
        try:
            brand_response = gemini_model.generate_content(brand_check_prompt)
            brand_result = brand_response.text.strip().lower()
            is_brand_tagged = "yes" in brand_result
            
            if is_brand_tagged:
                print(f"✅ Brand Detection: Brand account(s) detected in tags - Likely partnership")
                return True
            else:
                print(f"ℹ️ Brand Detection: No brand accounts detected in tags - Proceeding to content analysis")
        except Exception as e:
            print(f"⚠️ Brand detection failed: {str(e)} - Proceeding to content analysis")
    
    # Step 2: If no brands detected in tags, analyze caption and hashtags
    print("🔍 Step 2: Analyzing caption and hashtags for partnership indicators...")
    
    prompt = f"""
    You are an AI that analyzes social media posts to detect brand partnerships and sponsored content.
    
    Since no brand accounts were detected in the tagged usernames, analyze the following {platform} post content to determine if this is a brand partnership/sponsored post:
    
    POST CAPTION: "{caption}"
    HASHTAGS: {hashtags_text}
    
    Look for indicators of brand partnerships such as:
    - Explicit mentions of partnerships, sponsorships, or collaborations
    - Brand-specific hashtags (e.g., #ad, #sponsored, #partnership, #collab, #gifted, #pr)
    - Promotional language or call-to-actions
    - Brand mentions in captions
    - Commercial intent or product promotion
    - Disclosure language (e.g., "thanks to", "gifted by", "in partnership with", "collaboration with")
    - Product reviews or recommendations
    - Discount codes or affiliate links
    
    Respond with ONLY one word: "Yes" if this appears to be a brand partnership, or "No" if it doesn't.
    Be thorough but not overly sensitive - focus on clear commercial intent or explicit partnership indicators.
    """
    
    try:
        response = gemini_model.generate_content(prompt)
        result = response.text.strip().lower()
        is_partnership = "yes" in result
        print(f"✅ AI Partnership Detection: {'Brand Partnership Detected' if is_partnership else 'Not a Brand Partnership'}")
        return is_partnership
    except Exception as e:
        print(f"⚠️ AI partnership detection failed: {str(e)}")
        return False



async def process_instagram_user(username_input, platform="Instagram", existing_data=None):
    """Process a single Instagram username for rescaping"""
    username_input = username_input.strip().lstrip("@")
    print(f"\n{'='*50}")
    print(f"🔄 Rescaping: @{username_input}")
    print(f"{'='*50}")
    
    print("\n📡 Fetching profile data from ScrapeCreators API...")
    profile_url = f"https://api.scrapecreators.com/v1/instagram/profile?handle={username_input}"
    headers = {"x-api-key": SCRAPECREATORS_API_KEY}
    response = requests.get(profile_url, headers=headers)

    if response.status_code != 200:
        print(f"❌ Failed to fetch profile data: {response.status_code}")
        return None

    try:
        data_response = response.json()
        data = data_response["data"]["user"]

        full_name = data.get("full_name")
        bio = data.get("biography")
        avatar_url = data.get("profile_pic_url_hd")
        profile_link = f"https://instagram.com/{username_input}"
        category = data.get("category_name")
        followers = data.get("edge_followed_by", {}).get("count", 0)
        following = data.get("edge_follow", {}).get("count", 0)
        emails_in_bio = extract_emails(bio)
        bio_urls = get_bio_urls(data)

        print("\n🧑 Profile Info:")
        print(f"Username      : {username_input}")
        print(f"Full Name     : {full_name}")
        print(f"Bio           : {bio}")
        print(f"Emails in Bio : {', '.join(emails_in_bio) if emails_in_bio else 'None'}")
        print(f"Followers     : {followers}")
        print(f"Bio URLs  : {', '.join(bio_urls) if bio_urls else 'None'}")
        print(f"Following     : {following}")
        print(f"Profile Pic   : {avatar_url}")
        print(f"Profile URL   : {profile_link}")
        print(f"Category      : {category}")

    except Exception as e:
        print("❌ Error parsing ScrapeCreators profile data:", str(e))
        return None

    print(f"Category      : {category}")

    # Check follower count threshold
    if followers < 10_000:
        print(f"🚫 Skipping: Follower count {followers} below 10k minimum.")
        return None

    print("\n📡 Fetching post data from ScrapeCreators API...")
    scrapecreators_url = f"https://api.scrapecreators.com/v2/instagram/user/posts?handle={username_input}"
    posts_response = requests.get(scrapecreators_url, headers={"x-api-key": SCRAPECREATORS_API_KEY})

    if posts_response.status_code != 200:
        print(f"❌ Failed to fetch post data: {posts_response.status_code}")
        return None

    try:
        posts_data = posts_response.json().get("items", [])
        likes_list, comments_list, views_list = [], [], []
        all_hashtags, tagged_users, recent_posts, past_ad_placements, all_captions, all_locations, all_tagged_users_in_posts = [], [], [], [], [], [], []
        hidden_likes_count = 0

        print(f"\n📮 Found {len(posts_data)} posts. Analyzing first 12 posts...")

        for idx, post in enumerate(posts_data[:12], start=1):
            # Debug: Print all available fields in the first post
            if idx == 1:
                print(f"   Available post fields: {list(post.keys())}")
            
            caption_obj = post.get("caption", {})
            caption = caption_obj.get("text", "") if isinstance(caption_obj, dict) else str(caption_obj)
            all_captions.append(caption)
            usertags = post.get("usertags", {}).get("in", [])
            brand_usernames = [tag.get("user", {}).get("username") for tag in usertags if tag.get("user", {}).get("username")]
            all_tagged_users_in_posts.extend(brand_usernames)
        
            is_paid_partnership = post.get("is_paid_partnership", False)
            
            # Ensure hashtags are available before AI detection
            hashtags = extract_hashtags(caption)
            
            # Use AI to detect brand partnerships based on content analysis
            ai_partnership_detection = detect_brand_partnership_gemini(
                caption=caption,
                hashtags=hashtags,
                brand_tags=brand_usernames,
                platform=platform
            )
            

            
            # Combine API detection with AI detection (either can indicate partnership)
            is_sponsored_post = is_paid_partnership or ai_partnership_detection
            
            if is_sponsored_post and brand_usernames:
                past_ad_placements.extend(brand_usernames)
            
            like_hidden = post.get("like_and_view_counts_disabled", True)
            likes = post.get("like_count") if not like_hidden else None
            if not like_hidden:
                likes_list.append(likes or 0)

            comments = post.get("comment_count")
            comments_list.append(comments or 0)
            
            play_count = post.get("play_count")
            if play_count is not None:
                views_list.append(play_count)

            is_video = post.get("media_type") in [2, 8]
            is_carousel = post.get("carousel_media_count", 0) > 0
            
            location = post.get("location", {})
            location_info = { "name": location.get("name"), "id": location.get("id"), "slug": location.get("slug"), "address": location.get("address"), "city": location.get("city") } if location.get("name") else None
            if location_info:
                all_locations.append(location_info)
            
            # Handle timestamp conversion - check multiple possible field names
            timestamp = (post.get("taken_at_timestamp") or 
                        post.get("created_at") or 
                        post.get("timestamp") or
                        post.get("taken_at") or
                        post.get("date") or
                        post.get("published_at"))
            created_at = None
            
            # Debug: Print available timestamp fields
            print(f"   Timestamp fields: taken_at_timestamp={post.get('taken_at_timestamp')}, created_at={post.get('created_at')}, timestamp={post.get('timestamp')}, taken_at={post.get('taken_at')}, date={post.get('date')}, published_at={post.get('published_at')}")
            
            if timestamp:
                try:
                    # Convert Unix timestamp to ISO format
                    if isinstance(timestamp, (int, float)):
                        created_at = datetime.fromtimestamp(timestamp).isoformat()
                        print(f"   Converted timestamp: {created_at}")
                    elif isinstance(timestamp, str):
                        # If it's already a string, try to parse it
                        created_at = timestamp
                        print(f"   Using string timestamp: {created_at}")
                except (ValueError, TypeError, OSError) as e:
                    print(f"⚠️ Error converting timestamp {timestamp}: {e}")
                    created_at = None
            else:
                print(f"   No timestamp found in post data")
            
            media_urls = []
            if is_carousel:
                carousel_media = post.get("carousel_media", [])
                if carousel_media:
                    first_media = carousel_media[0]
                    if first_media.get("media_type") == 2:
                        video_versions = first_media.get("video_versions", [])
                        if video_versions:
                            media_urls.append(video_versions[0].get("url"))
                        else:
                            media_urls.append(first_media.get("display_uri"))
                    else:
                        image_versions = first_media.get("image_versions2", {}).get("candidates", [])
                        if image_versions:
                            media_urls.append(image_versions[0].get("url"))
                        else:
                            media_urls.append(first_media.get("display_uri"))

            else:
                if is_video:
                    media_urls = post.get("image_versions2", {}) \
                        .get("additional_candidates", {}) \
                        .get("igtv_first_frame", {}) \
                        .get("url")
                    
            
            hashtags = extract_hashtags(caption)
            all_hashtags.extend(hashtags)
            tagged_users.extend(brand_usernames)

            # Extract post code for Instagram URL construction
            post_code = post.get("code") or post.get("shortcode")
            
            # Construct Instagram post link
            post_link = f"https://www.instagram.com/p/{post_code}/" if post_code else None
            
            post_data = {
                "caption": caption,
                "likes": likes,
                "comments": comments,
                "views": play_count,
                "is_video": is_video,
                "is_carousel": is_carousel,
                "media_urls": media_urls,
                "hashtags": hashtags,
                "brand_tags": brand_usernames,
                "is_paid_partnership": is_sponsored_post,  # Use combined detection result
                "like_hidden": like_hidden,
                "location": location_info,
                "created_at": created_at,
                "post_code": post_code,  # Add post code for URL construction
                "post_link": post_link  # Add Instagram post link
            }
            recent_posts.append(post_data)

            print(f"\n📸 Post {idx}:")
            print(f"Type           : {'Video' if is_video else 'Image'}{' (Carousel)' if is_carousel else ''}")
            print(f"Likes          : {likes if not like_hidden else 'Hidden'}")
            print(f"Comments       : {comments}")
            print(f"Views          : {play_count if is_video else 'N/A'}")
            print(f"Brand Tags     : {', '.join(brand_usernames) if brand_usernames else 'None'}")
            print(f"Paid Partner   : {'Yes' if is_sponsored_post else 'No'}")
            print(f"Hashtags       : {', '.join(hashtags)}")
            print(f"Location       : {location_info['name'] if location_info and location_info.get('name') else 'None'}")
            print(f"Caption Preview: {caption[:100]}{'...' if len(caption) > 100 else ''}")


        likes_for_calc = [l for l in likes_list[3:12] if l is not None]
        comments_for_calc = [c for c in comments_list[3:12] if c is not None]
        views_for_calc = [v for v in views_list[3:12] if v is not None]


        avg_likes = sum(likes_list) // len(likes_list) if likes_list else 0
        avg_comments = sum(comments_list) // len(comments_list) if comments_list else 0
        avg_views = sum(views_list) // len(views_list) if views_list else 0
        total_likes = sum(likes_list)
        total_comments = sum(comments_list)
        engagement_rate = round(((total_likes + total_comments) / followers) * 100, 2) if followers else 0

        likes_data = {
            "avg_value": avg_likes,
            "hidden_likes_count": hidden_likes_count,
        }

        print("\n📊 Aggregated Stats:")
        print(f"Average Likes    : {avg_likes}", end="")
        if hidden_likes_count > 0:
            if hidden_likes_count > 6:
                print(f" (Most post likes are hidden; {hidden_likes_count} posts with hidden likes)")
            else:
                print(f" (A few post likes are hidden; {hidden_likes_count} posts with hidden likes)")
        else:
            print()
        print(f"Average Comments : {avg_comments}")
        print(f"Average Views    : {avg_views}")
        print(f"Engagement Rate  : {engagement_rate}%")
        print(f"Total Hashtags   : {len(set(all_hashtags))} unique")
        print(f"Brand Tags       : {len(set(tagged_users))} unique")
        print(f"Past Ad Partners : {len(set(past_ad_placements))}")

        # Calculate Buzz Score
        print("\n🧮 Calculating Buzz Score...")
        
        # Get historical data for comparison (use existing data if available)
        followers_last_week = 0
        avg_likes_last_week = 0
        avg_comments_last_week = 0
        median_views_last_week = 0
        
        if existing_data:
            followers_last_week = existing_data.get('followers_count', followers)
            avg_likes_last_week = existing_data.get('average_likes', {}).get('avg_value', avg_likes) if isinstance(existing_data.get('average_likes'), dict) else existing_data.get('average_likes', avg_likes)
            avg_comments_last_week = existing_data.get('average_comments', avg_comments)
            # For median views, we'll use the average views as a proxy since we don't store historical view data
            median_views_last_week = existing_data.get('average_views', avg_views)
        
        buzz_score_data = calculate_buzz_score(
            views_now=views_list,
            followers_now=followers,
            followers_last_week=followers_last_week,
            avg_likes_now=avg_likes,
            avg_likes_last_week=avg_likes_last_week,
            avg_comments_now=avg_comments,
            avg_comments_last_week=avg_comments_last_week,
            median_views_last_week=median_views_last_week
        )
        
        print(f"🎯 Buzz Score: {buzz_score_data['buzz_score']}")
        print(f"📈 Growth Score: {buzz_score_data['growth_score']}")
        print(f"💬 Engagement Score: {buzz_score_data['engagement_score']}")
        print(f"📊 Consistency Score: {buzz_score_data['consistency_score']}")

        # Check if user is health and wellness influencer using all available data
        is_health_wellness = is_health_wellness_influencer(
           bio=bio or "",
           all_captions=all_captions,
           all_hashtags=all_hashtags,
           username=username_input,
           category=category or ""  # Pass the fetched category for better accuracy
       )
        if not is_health_wellness:
            print("🚫 Skipping: User not identified as health and wellness influencer based on comprehensive analysis.")
            return None

        # Only predict niche and location if this is a new user (no existing data)
        if not existing_data:
            secondary_niche = predict_secondary_niche(all_hashtags, bio, all_tagged_users_in_posts)
            location = predict_freeform_location_instagram(all_captions, bio, all_locations)
        else:
            # Use existing values to preserve them during rescraping
            secondary_niche = existing_data.get('secondary_niche', 'General Health & Wellness')
            location = existing_data.get('locationRegion', 'Global')

        influencer_data = {
            "handle": username_input,
            "display_name": full_name or "",
            "profile_url": profile_link or "",
            "profile_image_url": avatar_url or "",
            "bio": bio or "",
            "platform": "Instagram",
            "primary_niche": "Health & Wellness",
            "secondary_niche": secondary_niche,
            "locationRegion": location,  # Using locationRegion as per schema
            "followers_count": followers or 0,
            "average_views": avg_views or 0,
            "average_comments": avg_comments or 0,
            "engagement_rate": float(engagement_rate) if engagement_rate else 0.0,
            "hashtags": list(set(all_hashtags)) if all_hashtags else [],
            "email": emails_in_bio[0] if emails_in_bio else None,
            "past_ad_placements": list(set(past_ad_placements)) if past_ad_placements else [],
            "average_likes": likes_data,
            "brand_tags": ", ".join(list(set(tagged_users))) if tagged_users else "",  # Convert to comma-separated string
            "bio_links": ", ".join(bio_urls) if bio_urls else "",  # Convert to comma-separated string
            "followers_change": 0,  # Default value
            "followers_change_type": "zero",  # Default value
            "engagement_rate_change": 0,  # Default value
            "engagement_rate_change_type": "zero",  # Default value
            "average_views_change": 0,  # Default value
            "average_views_change_type": "zero",  # Default value
            "average_likes_change": 0,  # Default value
            "average_likes_change_type": "zero",  # Default value
            "average_comments_change": 0,  # Default value
            "average_comments_change_type": "zero",  # Default value
            "buzz_score": buzz_score_data['buzz_score'],  # Calculated buzz score
            "location": location  # Keep both location and locationRegion for compatibility
        }

        for i in range(min(12, len(recent_posts))):
            post = recent_posts[i]
            influencer_data[f"recent_post_{i+1}"] = {
                "caption": post.get("caption", "") or "",
                "likes": post.get("likes", 0) or 0,
                "comments": post.get("comments", 0) or 0,
                "views": post.get("views", 0) or 0,
                "is_video": bool(post.get("is_video", False)),
                "is_carousel": bool(post.get("is_carousel", False)),
                "media_urls": post.get("media_urls", []) or [],
                "hashtags": post.get("hashtags", []) or [],
                "brand_tags": post.get("brand_tags", []) or [],
                "is_paid_partnership": bool(post.get("is_paid_partnership", False)),
                "like_hidden": bool(post.get("like_hidden", False)),
                "location": post.get("location"),
                "created_at": post.get("created_at"),
                "post_link": post.get("post_link")
            }

        # Check if creator has posted in the last 45 days
        print("\n📅 Checking creator activity...")
        if not is_creator_active(recent_posts, days_threshold=45):
            print(f"🚫 Skipping @{username_input}: No posts in the last 45 days")
            return {'skipped': True}

        print("\n💾 Preparing to update data in Supabase...")
        try:
            # Calculate changes if existing data is provided
            if existing_data:
                creator_id = existing_data.get('id')
                
                # Calculate changes (ensure proper types for database)
                old_followers = existing_data.get('followers_count', 0)
                followers_change = int(followers - old_followers)
                followers_change_type = "increase" if followers_change > 0 else ("decrease" if followers_change < 0 else "zero")
                
                old_engagement = existing_data.get('engagement_rate', 0)
                engagement_change = int(round(engagement_rate - old_engagement))
                engagement_change_type = "increase" if engagement_change > 0 else ("decrease" if engagement_change < 0 else "zero")
                
                old_avg_views = existing_data.get('average_views', 0)
                avg_views_change = int(avg_views - old_avg_views)
                avg_views_change_type = "increase" if avg_views_change > 0 else ("decrease" if avg_views_change < 0 else "zero")
                
                old_avg_likes = existing_data.get('average_likes', {}).get('avg_value', 0) if isinstance(existing_data.get('average_likes'), dict) else existing_data.get('average_likes', 0)
                avg_likes_change = int(avg_likes - old_avg_likes)
                avg_likes_change_type = "increase" if avg_likes_change > 0 else ("decrease" if avg_likes_change < 0 else "zero")
                
                old_avg_comments = existing_data.get('average_comments', 0)
                avg_comments_change = int(avg_comments - old_avg_comments)
                avg_comments_change_type = "increase" if avg_comments_change > 0 else ("decrease" if avg_comments_change < 0 else "zero")
                
                update_data = {
                    "followers_count": followers,
                    "average_views": avg_views,
                    "average_comments": avg_comments,
                    "average_likes": likes_data,
                    "engagement_rate": float(engagement_rate) if engagement_rate else 0.0,
                    "hashtags": list(set(all_hashtags)) if all_hashtags else [],
                    "past_ad_placements": list(set(past_ad_placements)) if past_ad_placements else [],
                    "brand_tags": ", ".join(list(set(tagged_users))) if tagged_users else "",  # Convert to comma-separated string
                    "followers_change": followers_change,
                    "followers_change_type": followers_change_type,
                    "engagement_rate_change": engagement_change,
                    "engagement_rate_change_type": engagement_change_type,
                    "average_views_change": avg_views_change,
                    "average_views_change_type": avg_views_change_type,
                    "average_likes_change": avg_likes_change,
                    "average_likes_change_type": avg_likes_change_type,
                    "average_comments_change": avg_comments_change,
                    "average_comments_change_type": avg_comments_change_type,
                    "buzz_score": buzz_score_data['buzz_score'],  # Add calculated buzz score
                    "updated_at": datetime.now().isoformat(),  # Update timestamp
                }
                
                # Add recent posts
                for i in range(min(12, len(recent_posts))):
                    post = recent_posts[i]
                    update_data[f"recent_post_{i+1}"] = {
                        "caption": post.get("caption", "") or "",
                        "likes": post.get("likes", 0) or 0,
                        "comments": post.get("comments", 0) or 0,
                        "views": post.get("views", 0) or 0,
                        "is_video": bool(post.get("is_video", False)),
                        "is_carousel": bool(post.get("is_carousel", False)),
                        "media_urls": post.get("media_urls", []) or [],
                        "hashtags": post.get("hashtags", []) or [],
                        "brand_tags": post.get("brand_tags", []) or [],
                        "is_paid_partnership": bool(post.get("is_paid_partnership", False)),
                        "like_hidden": bool(post.get("like_hidden", False)),
                        "location": post.get("location"),
                        "created_at": post.get("created_at"),
                        "post_link": post.get("post_link")
                    }
                
                # Store historical snapshot BEFORE updating
                print("\n💾 Storing historical snapshot...")
                store_historical_snapshot(
                    creator_id=creator_id,
                    handle=username_input,
                    platform="Instagram",
                    existing_data=existing_data,
                    new_metrics=update_data,
                    buzz_score_data=buzz_score_data
                )
                
                # Update existing record
                update_response = supabase.table("healthwellness").update(update_data).eq("id", creator_id).execute()
                
                if hasattr(update_response, 'error') and update_response.error:
                    print(f"❌ Error updating Supabase: {update_response.error}")
                    return None
                else:
                    print("\n✅ Successfully updated influencer data in Supabase!")
                    print(f"📊 Changes: Followers: {followers_change:+d}, Engagement: {engagement_change:+.2f}%, Views: {avg_views_change:+d}")
                    print(f"Past Ad Placements: {', '.join(past_ad_placements) if past_ad_placements else 'None found'}")
                    
                    print("\n⏭️ Skipping media download and upload process during rescraping...")
                    
                    # Insert sponsored posts into separate table (without media processing)
                    print("\n📝 Processing sponsored posts...")
                    insert_sponsored_posts(creator_id, username_input, recent_posts)
                    
                    return influencer_data
            else:
                # Fallback to insert if no existing data (shouldn't happen in rescrape mode)
                print("⚠️ No existing data found, inserting as new record...")
                insert_response = supabase.table("healthwellness").insert(influencer_data).execute()
            
            if hasattr(insert_response, 'error') and insert_response.error:
                print(f"❌ Error inserting into Supabase: {insert_response.error}")
                return None
            else:
                print("\n✅ Successfully saved influencer data to Supabase!")
                print(f"Past Ad Placements: {', '.join(past_ad_placements) if past_ad_placements else 'None found'}")
                
                # Get the inserted ID from the response
                if hasattr(insert_response, 'data') and insert_response.data:
                    inserted_data = insert_response.data[0] if isinstance(insert_response.data, list) else insert_response.data
                    creator_id = inserted_data.get('id')
                    
                    if creator_id:
                        print("\n⏭️ Skipping media download and upload process during rescraping...")
                        
                        # Insert sponsored posts into separate table (without media processing)
                        print("\n📝 Processing sponsored posts...")
                        insert_sponsored_posts(creator_id, username_input, recent_posts)
                    
                return influencer_data
        except Exception as e:
            print(f"❌ Supabase insertion error: {str(e)}")
            return None
        
    except Exception as e:
        print("❌ Error parsing ScrapeCreators post data:", e)
        traceback.print_exc()
        return None


# ==============================================================================
# --- TIKTOK SCRAPER LOGIC (UNCHANGED) ---
# ==============================================================================

async def process_tiktok_account(username, api_key, platform="TikTok", existing_data=None):
    """Process a single TikTok account for rescaping."""
    print(f"\n{'='*50}")
    print(f"🔄 Rescaping: @{username}")
    print(f"{'='*50}")

    api_url = f"https://api.scrapecreators.com/v3/tiktok/profile/videos?handle={username}"
    headers = {"x-api-key": api_key}
    response = requests.get(api_url, headers=headers)

    if response.status_code != 200:
        print(f"❌ Failed to fetch data: {response.status_code}")
        return None

    posts = safe_get(response.json(), ['aweme_list'], [])
    if not posts:
        print("❌ No posts found for this account")
        return None

    user_info = safe_get(posts[0], ['author'], {})
    bio = safe_get(user_info, ['signature'], '')
    followers = user_info.get('follower_count', 0)
    display_name = user_info.get('nickname', '')
    avatar_url = user_info.get('avatar_thumb', {}).get('url_list', [''])[0]
    profile_url = f"https://www.tiktok.com/@{user_info.get('unique_id', '')}"
    region = posts[0].get('region', "Global")
    
    # Extract emails from bio
    emails_in_bio = extract_emails(bio)
    
    print("\n🧑 Profile Info:")
    print(f"Username      : {username}")
    print(f"Display Name  : {display_name}")
    print(f"Bio           : {bio}")
    print(f"Emails in Bio : {', '.join(emails_in_bio) if emails_in_bio else 'None'}")
    print(f"Followers     : {followers}")
    print(f"Profile Pic   : {avatar_url}")
    print(f"Profile URL   : {profile_url}")
    print(f"Region        : {region}")

    if followers < 10000:
        print(f"🚫 Skipping: Follower count {followers} below 10k minimum.")
        return None

    # Process TikTok posts to get captions and hashtags for health and wellness classification
    likes_list, comments_list, views_list, all_hashtags, all_tagged_users, recent_posts, past_ad_placements, all_captions = [], [], [], [], [], [], [], []
    all_tagged_users_in_posts = []

    print(f"\n📮 Found {len(posts)} posts. Analyzing first 12 posts...")

    for idx, post in enumerate(posts[:12], start=1):
        # Debug: Print all available fields in the first post
        if idx == 1:
            print(f"   Available post fields: {list(post.keys())}")
        
        caption = post.get('desc', '')
        stats = post.get('statistics', {})
        likes = stats.get('digg_count', 0)
        comments = stats.get('comment_count', 0)
        views = stats.get('play_count', 0)
        hashtags = [tag.lower() for tag in re.findall(r"#(\w+)", caption or "")]
        tagged_users = re.findall(r"@(\w+)", caption or "")
        video_url = post.get('video', {}).get('ai_dynamic_cover', {}).get('url_list', [''])[0]
        
        all_tagged_users_in_posts.extend(tagged_users)
        all_hashtags.extend(hashtags)
        all_tagged_users.extend(tagged_users)
        all_captions.append(caption)

        is_paid_partnership = post.get("commerce_info", {}).get("bc_label_test_text", "") == "Paid partnership"
        
        # Use AI to detect brand partnerships based on content analysis
        ai_partnership_detection = detect_brand_partnership_gemini(
            caption=caption,
            hashtags=hashtags,
            brand_tags=tagged_users,
            platform=platform
        )
        
        # Combine API detection with AI detection (either can indicate partnership)
        is_sponsored_post = is_paid_partnership or ai_partnership_detection
        
        if is_sponsored_post and tagged_users:
            past_ad_placements.extend(tagged_users)

        # Extract TikTok posting time
        created_at = None
        create_time = post.get('create_time')
        if create_time:
            try:
                created_at = datetime.fromtimestamp(create_time).isoformat()
                print(f"   Converted timestamp: {created_at}")
            except (ValueError, TypeError):
                created_at = None
        else:
            print(f"   No timestamp found in post data")

        likes_list.append(likes)
        comments_list.append(comments)
        views_list.append(views)

        # Extract TikTok post ID for URL construction
        post_id = post.get('aweme_id')
        post_link = f"https://www.tiktok.com/@{username}/video/{post_id}" if post_id else None
        
        recent_posts.append({
            "caption": caption, "likes": likes, "comments": comments, "views": views,
            "hashtags": hashtags, "tagged_users": tagged_users, "video_url": video_url,
            "is_paid_partnership": is_sponsored_post,  # Use combined detection result
            "is_video": True, "is_carousel": False, "created_at": created_at,
            "post_link": post_link  # Add TikTok post link
        })

        print(f"\n📸 Post {idx}:")
        print(f"Type           : Video")
        print(f"Likes          : {likes}")
        print(f"Comments       : {comments}")
        print(f"Views          : {views}")
        print(f"Brand Tags     : {', '.join(tagged_users) if tagged_users else 'None'}")
        print(f"Paid Partner   : {'Yes' if is_sponsored_post else 'No'}")
        print(f"Hashtags       : {', '.join(hashtags)}")
        print(f"Caption Preview: {caption[:100]}{'...' if len(caption) > 100 else ''}")

    # Check if user is health and wellness influencer using all available data
    is_health_wellness = is_health_wellness_influencer(
        bio=bio or "", 
        all_captions=all_captions, 
        all_hashtags=all_hashtags, 
        username=username
    )
    if not is_health_wellness:
        print("🚫 Skipping: User not identified as health and wellness influencer based on comprehensive analysis.")
        return None

    # Calculate statistics using all posts (like Instagram)
    avg_likes = sum(likes_list) // len(likes_list) if likes_list else 0
    avg_comments = sum(comments_list) // len(comments_list) if comments_list else 0
    avg_views = sum(views_list) // len(views_list) if views_list else 0
    total_likes = sum(likes_list)
    total_comments = sum(comments_list)
    engagement_rate = round(((total_likes + total_comments) / followers) * 100, 2) if followers else 0

    likes_data = {
        "avg_value": avg_likes,
        "hidden_likes_count": 0,  # TikTok doesn't have hidden likes
    }

    print("\n📊 Aggregated Stats:")
    print(f"Average Likes    : {avg_likes}")
    print(f"Average Comments : {avg_comments}")
    print(f"Average Views    : {avg_views}")
    print(f"Engagement Rate  : {engagement_rate}%")
    print(f"Total Hashtags   : {len(set(all_hashtags))} unique")
    print(f"Brand Tags       : {len(set(all_tagged_users))} unique")
    print(f"Past Ad Partners : {len(set(past_ad_placements))}")

    # Calculate Buzz Score
    print("\n🧮 Calculating Buzz Score...")
    
    # Get historical data for comparison (use existing data if available)
    followers_last_week = 0
    avg_likes_last_week = 0
    avg_comments_last_week = 0
    median_views_last_week = 0
    
    if existing_data:
        followers_last_week = existing_data.get('followers_count', followers)
        avg_likes_last_week = existing_data.get('average_likes', {}).get('avg_value', avg_likes) if isinstance(existing_data.get('average_likes'), dict) else existing_data.get('average_likes', avg_likes)
        avg_comments_last_week = existing_data.get('average_comments', avg_comments)
        # For median views, we'll use the average views as a proxy since we don't store historical view data
        median_views_last_week = existing_data.get('average_views', avg_views)
    
    buzz_score_data = calculate_buzz_score(
        views_now=views_list,
        followers_now=followers,
        followers_last_week=followers_last_week,
        avg_likes_now=avg_likes,
        avg_likes_last_week=avg_likes_last_week,
        avg_comments_now=avg_comments,
        avg_comments_last_week=avg_comments_last_week,
        median_views_last_week=median_views_last_week
    )
    
    print(f"🎯 Buzz Score: {buzz_score_data['buzz_score']}")
    print(f"📈 Growth Score: {buzz_score_data['growth_score']}")
    print(f"💬 Engagement Score: {buzz_score_data['engagement_score']}")
    print(f"📊 Consistency Score: {buzz_score_data['consistency_score']}")

    
    # Only predict niche and location if this is a new user (no existing data)
    if not existing_data:
        secondary_niche = predict_secondary_niche(all_hashtags, bio, all_tagged_users_in_posts)
        profile_region = posts[0].get('region', "Global")
        location = predict_freeform_location_tiktok(all_captions, bio, profile_region)
    else:
        # Use existing values to preserve them during rescraping
        secondary_niche = existing_data.get('secondary_niche', 'General Health & Wellness')
        location = existing_data.get('locationRegion', 'Global')

    influencer_data = {
        "handle": username,
        "display_name": display_name or "",
        "profile_url": profile_url or "",
        "profile_image_url": avatar_url or "",
        "bio": bio or "",
        "platform": "TikTok",
        "primary_niche": "Health & Wellness",
        "secondary_niche": secondary_niche,
        "locationRegion": location,  # Using locationRegion as per schema
        "followers_count": followers or 0,
        "average_views": avg_views or 0,
        "average_comments": avg_comments or 0,
        "engagement_rate": float(engagement_rate) if engagement_rate else 0.0,
        "hashtags": list(set(all_hashtags)) if all_hashtags else [],
        "email": emails_in_bio[0] if emails_in_bio else None,
        "past_ad_placements": list(set(past_ad_placements)) if past_ad_placements else [],
        "average_likes": likes_data,
        "brand_tags": ", ".join(list(set(all_tagged_users))) if all_tagged_users else "",  # Convert to comma-separated string
        "bio_links": "",  # TikTok doesn't have bio links
        "followers_change": 0,  # Default value
        "followers_change_type": "zero",  # Default value
        "engagement_rate_change": 0,  # Default value
        "engagement_rate_change_type": "zero",  # Default value
        "average_views_change": 0,  # Default value
        "average_views_change_type": "zero",  # Default value
        "average_likes_change": 0,  # Default value
        "average_likes_change_type": "zero",  # Default value
        "average_comments_change": 0,  # Default value
        "average_comments_change_type": "zero",  # Default value
        "buzz_score": buzz_score_data['buzz_score'],  # Calculated buzz score
        "location": location  # Keep both location and locationRegion for compatibility
    }

    for i in range(min(12, len(recent_posts))):
        post = recent_posts[i]
        influencer_data[f"recent_post_{i+1}"] = {
            "caption": post.get("caption", "") or "",
            "likes": post.get("likes", 0) or 0,
            "comments": post.get("comments", 0) or 0,
            "views": post.get("views", 0) or 0,
            "is_video": bool(post.get("is_video", True)),
            "is_carousel": bool(post.get("is_carousel", False)),
            "video_url": post.get("video_url", ""),
            "hashtags": post.get("hashtags", []) or [],
            "brand_tags": post.get("tagged_users", []) or [],
            "is_paid_partnership": bool(post.get("is_paid_partnership", False)),
            "like_hidden": False,  # TikTok doesn't have hidden likes
            "location": None,  # TikTok doesn't have location tags
            "created_at": post.get("created_at"),
            "post_link": post.get("post_link")
        }

    # Check if creator has posted in the last 45 days
    print("\n📅 Checking creator activity...")
    if not is_creator_active(recent_posts, days_threshold=45):
        print(f"🚫 Skipping @{username}: No posts in the last 45 days")
        return {'skipped': True}

    # Calculate changes if existing data is provided
    if existing_data:
        creator_id = existing_data.get('id')
        
        # Calculate changes (ensure proper types for database)
        old_followers = existing_data.get('followers_count', 0)
        followers_change = int(followers - old_followers)
        followers_change_type = "increase" if followers_change > 0 else ("decrease" if followers_change < 0 else "zero")
        
        old_engagement = existing_data.get('engagement_rate', 0)
        engagement_change = int(round(engagement_rate - old_engagement))
        engagement_change_type = "increase" if engagement_change > 0 else ("decrease" if engagement_change < 0 else "zero")
        
        old_avg_views = existing_data.get('average_views', 0)
        avg_views_change = int(avg_views - old_avg_views)
        avg_views_change_type = "increase" if avg_views_change > 0 else ("decrease" if avg_views_change < 0 else "zero")
        
        old_avg_likes = existing_data.get('average_likes', {}).get('avg_value', 0) if isinstance(existing_data.get('average_likes'), dict) else existing_data.get('average_likes', 0)
        avg_likes_change = int(avg_likes - old_avg_likes)
        avg_likes_change_type = "increase" if avg_likes_change > 0 else ("decrease" if avg_likes_change < 0 else "zero")
        
        old_avg_comments = existing_data.get('average_comments', 0)
        avg_comments_change = int(avg_comments - old_avg_comments)
        avg_comments_change_type = "increase" if avg_comments_change > 0 else ("decrease" if avg_comments_change < 0 else "zero")
        
        # Update influencer_data with changes
        influencer_data["followers_change"] = followers_change
        influencer_data["followers_change_type"] = followers_change_type
        influencer_data["engagement_rate_change"] = engagement_change
        influencer_data["engagement_rate_change_type"] = engagement_change_type
        influencer_data["average_views_change"] = avg_views_change
        influencer_data["average_views_change_type"] = avg_views_change_type
        influencer_data["average_likes_change"] = avg_likes_change
        influencer_data["average_likes_change_type"] = avg_likes_change_type
        influencer_data["average_comments_change"] = avg_comments_change
        influencer_data["average_comments_change_type"] = avg_comments_change_type
        
        influencer_data['creator_id'] = creator_id
    
    # Add buzz score components to returned data for historical tracking
    influencer_data['growth_score'] = buzz_score_data.get('growth_score', 0)
    influencer_data['engagement_score'] = buzz_score_data.get('engagement_score', 0)
    influencer_data['consistency_score'] = buzz_score_data.get('consistency_score', 0)

    return influencer_data



# ==============================================================================
# --- MAIN EXECUTION LOGIC ---
# ==============================================================================

def fetch_with_retry(table_name, offset, page_size, max_retries=3):
    """
    Fetch data from Supabase with retry logic.
    
    Args:
        table_name: Name of the table to fetch from
        offset: Offset for pagination
        page_size: Number of records to fetch
        max_retries: Maximum number of retry attempts
    
    Returns:
        Response data from Supabase
    """
    for attempt in range(max_retries):
        try:
            print(f"📥 Fetching records {offset} to {offset + page_size - 1}... (attempt {attempt + 1}/{max_retries})")
            response = supabase.table(table_name).select("*").range(offset, offset + page_size - 1).execute()
            return response
        except Exception as e:
            if attempt < max_retries - 1:
                wait_time = (attempt + 1) * 2  # Exponential backoff: 2s, 4s, 6s
                print(f"⚠️ Error fetching data: {e}. Retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                print(f"❌ Failed after {max_retries} attempts: {e}")
                raise

async def main():
    """Main function to fetch creators from Supabase and rescrape them in batches."""
    # Initialize statistics tracker
    stats = ScrapingStats()
    
    # Display welcome banner
    console.clear()
    console.print(Panel.fit(
        "[bold cyan]🔄 BuzzBerry Creator Rescraper[/bold cyan]\n"
        "[yellow]Starting batch processing of creators...[/yellow]",
        border_style="bright_blue"
    ))
    console.print("\n")
    
    page_size = 100  # Process 100 creators at a time
    offset = 0
    batch_number = 1
    
    while True:
        stats.current_batch = batch_number
        
        console.print(f"\n[bold cyan]📦 BATCH {batch_number}[/bold cyan]: Fetching creators {offset + 1} to {offset + page_size}...")
        
        # Fetch batch of creators
        try:
            response = fetch_with_retry("healthwellness", offset, page_size)
            
            if not response.data:
                console.print("[bold green]✅ No more creators to fetch. Batch processing complete![/bold green]")
                break
            
            creators_batch = response.data
            console.print(f"[green]✓ Fetched {len(creators_batch)} creators in this batch[/green]\n")
            
        except Exception as e:
            console.print(f"[bold red]❌ Error fetching batch: {e}[/bold red]")
            break
        
        # Process this batch with progress bar
        console.print(f"[bold yellow]🔄 Processing batch {batch_number} ({len(creators_batch)} creators)...[/bold yellow]\n")
        
        for idx, creator in enumerate(creators_batch, 1):
            username = creator.get('handle', '').strip()
            platform = creator.get('platform', '').strip().lower()
            
            # Update current processing info
            stats.current_creator = f"@{username}"
            stats.current_platform = platform.capitalize()
            stats.total_processed += 1
            
            # Display live dashboard every 5 creators
            if stats.total_processed % 5 == 0:
                console.clear()
                console.print(stats.generate_dashboard())
            
            if not username or not platform:
                console.print(f"[yellow]⚠️ Skipping creator with missing handle or platform: {creator.get('id')}[/yellow]")
                stats.increment_failed(platform or "Unknown", "Missing handle or platform")
                continue
            
            # Check if creator was updated within the last 7 days
            updated_at = creator.get('updated_at')
            if updated_at:
                try:
                    # Parse the updated_at timestamp
                    updated_date = datetime.fromisoformat(updated_at.replace('Z', '+00:00'))
                    current_time = datetime.now(updated_date.tzinfo) if updated_date.tzinfo else datetime.now()
                    days_since_update = (current_time - updated_date).days
                    
                    if days_since_update < 7:
                        console.print(f"[dim]⏭️ Skipping @{username}: Updated {days_since_update} days ago (within 7-day threshold)[/dim]")
                        stats.total_skipped_recent += 1
                        continue
                except (ValueError, TypeError) as e:
                    console.print(f"[yellow]⚠️ Could not parse updated_at for @{username}: {e}. Proceeding with rescrape...[/yellow]")

            
            result = None
            if platform == 'instagram':
                # Await the async function with existing data
                try:
                    result = await process_instagram_user(username, platform.capitalize(), existing_data=creator)
                    if result and isinstance(result, dict) and result.get('skipped'):
                        stats.total_skipped_inactive += 1
                        console.print(f"[dim]⏭️ @{username} skipped (inactive)[/dim]")
                    elif result:
                        stats.increment_success(platform)
                        console.print(f"[green]✅ @{username} updated successfully[/green]")
                    else:
                        stats.increment_failed(platform, "Processing failed")
                        console.print(f"[red]❌ @{username} failed to update[/red]")
                except Exception as e:
                    stats.increment_failed(platform, str(e))
                    console.print(f"[red]❌ Error processing @{username}: {str(e)[:100]}[/red]")

            elif platform == 'tiktok':
                # Await the async function with existing data
                try:
                    result = await process_tiktok_account(username, SCRAPECREATORS_API_KEY, platform.capitalize(), existing_data=creator)
                    if result and isinstance(result, dict) and result.get('skipped'):
                        stats.total_skipped_inactive += 1
                        console.print(f"[dim]⏭️ @{username} skipped (inactive)[/dim]")
                    elif result:
                        try:
                            creator_id = result.pop('creator_id', None)
                            if creator_id:
                                # Prepare update data with only dynamic fields
                                update_data = {
                                    "followers_count": result.get("followers_count"),
                                    "average_views": result.get("average_views"),
                                    "average_comments": result.get("average_comments"),
                                    "average_likes": result.get("average_likes"),
                                    "engagement_rate": result.get("engagement_rate"),
                                    "hashtags": result.get("hashtags"),
                                    "past_ad_placements": result.get("past_ad_placements"),
                                    "brand_tags": result.get("brand_tags"),  # Already converted to string in influencer_data
                                    "followers_change": result.get("followers_change"),
                                    "followers_change_type": result.get("followers_change_type"),
                                    "engagement_rate_change": result.get("engagement_rate_change"),
                                    "engagement_rate_change_type": result.get("engagement_rate_change_type"),
                                    "average_views_change": result.get("average_views_change"),
                                    "average_views_change_type": result.get("average_views_change_type"),
                                    "average_likes_change": result.get("average_likes_change"),
                                    "average_likes_change_type": result.get("average_likes_change_type"),
                                    "average_comments_change": result.get("average_comments_change"),
                                    "average_comments_change_type": result.get("average_comments_change_type"),
                                    "buzz_score": result.get("buzz_score"),  # Add calculated buzz score
                                    "updated_at": datetime.now().isoformat(),  # Update timestamp
                                }
                                
                                # Add recent posts
                                for i in range(1, 13):
                                    post_key = f"recent_post_{i}"
                                    if post_key in result:
                                        update_data[post_key] = result[post_key]
                                
                                # Store historical snapshot BEFORE updating
                                print("\n💾 Storing historical snapshot...")
                                
                                # Get buzz_score_data from result
                                buzz_score_data_tiktok = {
                                    'buzz_score': result.get('buzz_score', 0),
                                    'growth_score': result.get('growth_score', 0),
                                    'engagement_score': result.get('engagement_score', 0),
                                    'consistency_score': result.get('consistency_score', 0)
                                }
                                
                                store_historical_snapshot(
                                    creator_id=creator_id,
                                    handle=username,
                                    platform="TikTok",
                                    existing_data=creator,
                                    new_metrics=update_data,
                                    buzz_score_data=buzz_score_data_tiktok
                                )
                                
                                response = supabase.table("healthwellness").update(update_data).eq("id", creator_id).execute()
                                if hasattr(response, 'error') and response.error:
                                    console.print(f"[red]❌ Supabase error for @{username}: {response.error}[/red]")
                                    stats.increment_failed(platform, f"Supabase error: {response.error}")
                                else:
                                    console.print(f"[green]✅ @{username} updated successfully[/green]")
                                    stats.increment_success(platform)
                                    
                                    # Insert sponsored posts into separate table (without media processing)
                                    recent_posts = [result.get(f"recent_post_{i+1}") for i in range(12) if result.get(f"recent_post_{i+1}")]
                                    insert_sponsored_posts(creator_id, username, recent_posts)
                        except Exception as e:
                            console.print(f"[red]❌ Supabase error for @{username}: {str(e)[:100]}[/red]")
                            stats.increment_failed(platform, str(e))
                    else:
                        stats.increment_failed(platform, "Processing failed")
                        console.print(f"[red]❌ @{username} failed to process[/red]")
                    await asyncio.sleep(1) # Rate limit between TikTok API calls
                except Exception as e:
                    stats.increment_failed(platform, str(e))
                    console.print(f"[red]❌ Error processing @{username}: {str(e)[:100]}[/red]")

            else:
                console.print(f"[yellow]⚠️ Invalid platform '{platform}' for user {username}. Skipping...[/yellow]")
                stats.increment_failed(platform or "Unknown", "Invalid platform")
        
        # Batch summary - show dashboard
        console.clear()
        console.print(stats.generate_dashboard())
        console.print(f"\n[bold green]✅ BATCH {batch_number} COMPLETE![/bold green]")
        console.print(f"[cyan]Processed {len(creators_batch)} creators in this batch[/cyan]\n")
        
        # Check if we should continue
        if len(creators_batch) < page_size:
            console.print("[bold green]✅ Last batch processed. No more creators to fetch.[/bold green]")
            break
        
        # Move to next batch
        offset += page_size
        batch_number += 1
    
    # Final summary - display comprehensive report
    console.clear()
    stats.generate_final_report()

if __name__ == "__main__":
    asyncio.run(main())