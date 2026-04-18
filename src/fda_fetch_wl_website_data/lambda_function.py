"""
FDA Warning Letters Fetch Website Data Lambda

Scrapes the FDA warning letters index page, parses letter listings,
and writes raw CSV snapshots to the S3 bronze layer. Triggers the
downstream download pipeline by updating the DynamoDB tracking table
with newly discovered letter URLs.
"""
import json
import requests
from bs4 import BeautifulSoup
import boto3
from datetime import datetime
import logging
import csv
import io
import os
# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

def get_warning_letter_url_id(url):
    """Get the ID from the warning letter URL"""
    if not url:
        return None
    return url.split('/')[-1]

def parse_table(html):
    """Parse the FDA warning letters table from HTML"""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find('table', {'id': 'datatable'})
    
    if not table:
        return []
    
    tbody = table.find('tbody')
    if not tbody:
        return []
    
    rows = tbody.find_all('tr')
    data = []
    
    for row in rows:
        cols = row.find_all('td')
        if len(cols) < 8:
            continue
        
        posted_date = cols[0].find('time').get('datetime') if cols[0].find('time') else cols[0].get_text(strip=True)
        letter_issue_date = cols[1].find('time').get('datetime') if cols[1].find('time') else cols[1].get_text(strip=True)
        
        company_link = cols[2].find('a')
        company_name = company_link.get_text(strip=True) if company_link else cols[2].get_text(strip=True)
        warning_letter_url = company_link['href'] if company_link else None
        warning_letter_url_id = get_warning_letter_url_id(warning_letter_url)
        
        issuing_office = cols[3].get_text(strip=True)
        subject = cols[4].get_text(strip=True)
        response_letter = cols[5].get_text(strip=True)
        closeout_letter = cols[6].get_text(strip=True)
        excerpt = cols[7].get_text(strip=True)
        
        data.append({
            'posted_date': posted_date,
            'letter_issue_date': letter_issue_date,
            'company_name': company_name,
            'warning_letter_url': warning_letter_url,
            'warning_letter_url_id': warning_letter_url_id,
            'issuing_office': issuing_office,
            'subject': subject,
            'response_letter': response_letter,
            'closeout_letter': closeout_letter,
            'excerpt': excerpt
        })
    
    return data

def save_csv_local(data, filename=None):
    """Save data to local CSV file using csv module"""
    try:
        if not data:
            logger.warning("No data to save locally")
            return None
        
        # Generate filename if not provided
        if not filename:
            now = datetime.utcnow()
            date_string = now.strftime('%Y-%m-%d')
            filename = f"{date_string}_fda_warning_letters_raw.csv"
        
        # Write CSV file
        with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
            fieldnames = data[0].keys()
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(data)
        
        logger.info(f"Data saved locally to: {filename}")
        return filename
        
    except Exception as e:
        logger.error(f"Error saving CSV locally: {e}")
        return None

def save_to_s3(data, bucket_name, s3_path):
    """Save data to S3 with daily folder structure using CSV module instead of pandas"""
    try:
        # Validate inputs
        if not bucket_name:
            raise ValueError("bucket_name is required")
        if not s3_path:
            raise ValueError("s3_path is required")
        
        s3 = boto3.client('s3')
        
        # Create CSV data using the csv module
        output = io.StringIO()
        if data:
            fieldnames = data[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(data)
        
        csv_data = output.getvalue()
        
        # Generate timestamp and daily folder structure
        now = datetime.utcnow()
        year = now.strftime('%Y')
        month = now.strftime('%m')
        day = now.strftime('%d')
        _ = now.strftime('%Y%m%d_%H%M%S')  # unused but kept for future logging
        date_string = now.strftime('%Y-%m-%d')
        
        filename = f"{date_string}_fda_warning_letters_raw.csv"
        
        # Create path with daily structure: path/2025/8/2/filename
        s3_key = f"{s3_path.rstrip('/')}/{year}/{month}/{day}/{filename}"
        
        # Upload to S3
        s3.put_object(
            Bucket=bucket_name,
            Key=s3_key,
            Body=csv_data,
            ContentType='text/csv'
        )
        
        logger.info(f"Data saved to S3: s3://{bucket_name}/{s3_key}")
        return {
            'success': True,
            'bucket': bucket_name,
            'key': s3_key,
            'filename': filename
        }
        
    except Exception as e:
        logger.error(f"Error saving to S3: {e}")
        return {
            'success': False,
            'error': str(e)
        }

def lambda_handler(event, context):
    """
    Lambda function that scrapes FDA warning letters and saves to S3
    """
    try:
        # Get configuration from environment variables
        bucket_name = os.getenv('S3_BUCKET_NAME')
        s3_path = os.getenv('S3_WL_INFO_BRONZE_PATH')
        
        # Validate required environment variables
        if not bucket_name:
            raise ValueError("S3_BUCKET_NAME environment variable is required")
        if not s3_path:
            raise ValueError("S3_WL_INFO_BRONZE_PATH environment variable is required")
        
        logger.info(f"Using bucket: {bucket_name}, path: {s3_path}")
        
        url = "https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters"
        
        # Set up session with headers
        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Connection': 'keep-alive'
        })
        
        # Fetch the page
        logger.info("Fetching FDA warning letters page...")
        response = session.get(url, timeout=30)
        response.raise_for_status()
        
        # Parse the data
        data = parse_table(response.text)
        
        if data:
            # Print summary without pandas
            print(f"\n==== SCRAPED {len(data)} FDA WARNING LETTERS ====")
            for i, record in enumerate(data[:3]):  # Show first 3 records
                print(f"Record {i+1}: {record['company_name']} - {record['subject']}")
            if len(data) > 3:
                print(f"... and {len(data) - 3} more records")
            print(f"== END OF DATA ==\n")
            
            # Save CSV locally
            save_csv_local(data)
            
            # Save to S3
            s3_result = save_to_s3(data, bucket_name, s3_path)
  
            return {
                'statusCode': 200,
                'headers': {
                    'Content-Type': 'application/json'
                },
                'body': json.dumps({
                    'message': f"Successfully scraped {len(data)} FDA warning letters",
                    'record_count': len(data),
                    'bucket_name': bucket_name,
                    's3_path': s3_path,
                    's3_upload': s3_result,
                    'timestamp': datetime.utcnow().isoformat(),
                    'Test': 'Test'
                })
            }
        else:
            return {
                'statusCode': 200,
                'headers': {
                    'Content-Type': 'application/json'
                },
                'body': json.dumps({
                    'message': 'No data found - website likely requires JavaScript',
                    'record_count': 0,
                    'suggestion': 'Consider using Playwright for JavaScript-dependent sites',
                    'timestamp': datetime.utcnow().isoformat()
                })
            }
            
    except Exception as e:
        logger.error(f"Lambda execution failed: {e}")
        return {
            'statusCode': 500,
            'headers': {
                'Content-Type': 'application/json'
            },
            'body': json.dumps({
                'error': str(e),
                'message': 'Scraping failed',
                'timestamp': datetime.utcnow().isoformat()
            })
        }