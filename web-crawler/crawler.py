import psycopg2
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from bs4 import BeautifulSoup
import time
import random
import logging
from urllib.parse import urljoin
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('costco_crawler.log'),
        logging.StreamHandler()
    ]
)

class CostcoScraper:
    def __init__(self):
        self.base_url = "https://www.costco.com"
        self.categories = {
            "Headphones": "https://www.costco.com/headphones.html",
            "Televisions": "https://www.costco.com/televisions.html",
            "Laptops": "https://www.costco.com/laptops.html",
            "Smart Home": "https://www.costco.com/smart-home.html",
            "Cell Phones": "https://www.costco.com/cell-phones.html",
            "Audio Video": "https://www.costco.com/audio-video.html",
            "Wearables": "https://www.costco.com/wearable-technology.html",
            "Cameras": "https://www.costco.com/cameras-camcorders.html"
        }
        self.driver = self._init_driver()
        self.timeout = 30
        self.max_retries = 3

    def _init_driver(self):
        options = Options()
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option('useAutomationExtension', False)
        driver = webdriver.Chrome(options=options)
        driver.execute_cdp_cmd('Network.setUserAgentOverride', {
            "userAgent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        })
        return driver

    def _get_with_retry(self, url):
        for attempt in range(self.max_retries):
            try:
                self.driver.get(url)
                WebDriverWait(self.driver, self.timeout).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "div.product, div.product-tile, [data-item-id]"))
                )
                return self.driver.page_source
            except Exception as e:
                logging.warning(f"Attempt {attempt + 1} failed for {url}: {str(e)}")
                if attempt == self.max_retries - 1:
                    raise
                time.sleep(random.uniform(5, 10))
        return None

    def scrape_category(self, category_name, category_url):
        products = []
        current_url = category_url
        page_num = 1

        try:
            while current_url and len(products) < 300: # Limit to 300 products per category for testing
                logging.info(f"Scraping {category_name} page {page_num}")
                html = self._get_with_retry(current_url)
                if not html:
                    break
                # Save HTML for debugging (optional)
                # with open(f'debug_{category_name.lower().replace(" ", "_")}_page_{page_num}.html', 'w', encoding='utf-8') as f:
                #     f.write(html)
                page_products = self._parse_products(html, category_name)
                products.extend(page_products)
                logging.info(f"Found {len(page_products)} products on this page (Total: {len(products)}) for {category_name}")
                next_page = self._get_next_page_url(html)
                if not next_page:
                    logging.info(f"No next page found for {category_name}.")
                    break
                current_url = urljoin(self.base_url, next_page)
                page_num += 1
                time.sleep(random.uniform(8, 15)) # Be respectful with delays
        except Exception as e:
            logging.error(f"Error scraping {category_name}: {str(e)}")
        return products

    def _parse_products(self, html, category_name):
        soup = BeautifulSoup(html, 'html.parser')
        products = []
        # More robust selectors based on observed Costco structure
        product_selectors = [
            'div.product-tile-set div.product-tile',
            'div[data-item-id]',
            'div.product',
            'div[data-product-id]'
        ]
        items = []
        for selector in product_selectors:
            items = soup.select(selector)
            if items:
                logging.debug(f"Found {len(items)} items with selector: {selector}")
                break

        if not items:
            logging.warning(f"No products found on page with selectors: {product_selectors}")
            return products

        for item in items:
            try:
                product = {
                    'product_id': self._get_product_id(item),
                    'product_name': self._get_product_name(item),
                    'category': category_name,
                    'price': self._get_price(item),
                    'discount_price': self._get_discount_price(item),
                    'stock_status': self._get_stock_status(item),
                    'customer_rating': self._get_rating(item),
                    'number_of_reviews': self._get_review_count(item),
                    'product_description': self._get_description(item),
                    'page_url': self._get_product_url(item)
                }
                # Basic validation
                if product['product_id'] and product['product_name'] != "Unknown Product":
                    products.append(product)
                else:
                    logging.debug(f"Skipping item due to missing ID or Name: {item.prettify()}")
            except Exception as e:
                logging.warning(f"Error parsing product item: {str(e)}\nItem HTML: {item.prettify()[:500]}...") # Log part of the problematic HTML
                continue
        return products

    def _get_product_id(self, item):
        # Prioritize data-item-id or data-product-id
        product_id = item.get('data-item-id') or item.get('data-product-id')
        if product_id:
            return product_id
        # Fallback to link href parsing if necessary
        link = item.select_one('a.product-image-url, a.description')
        if link and link.get('href'):
            # Extract potential ID from URL (e.g., .product.100001.html)
            parts = link['href'].split('.')
            if len(parts) > 2 and parts[-2].isdigit():
                return parts[-2]
        # Last resort: hash (less reliable)
        return "ID_" + str(hash(str(item)))

    def _get_product_name(self, item):
        selectors = [
            'span.description',
            'p.description',
            'a.description', # Often the product link contains the name
            'div.product-title',
            '[itemprop="name"]',
            'h1', 'h2', 'h3' # Less common in product tiles
        ]
        for selector in selectors:
            element = item.select_one(selector)
            if element:
                name = element.get_text(strip=True)
                if name: return name
        return "Unknown Product"

    def _get_price(self, item):
        selectors = [
            'div.price',
            'span.price',
            'div.product-price span.value',
            '[itemprop="price"]'
        ]
        for selector in selectors:
            element = item.select_one(selector)
            if element:
                price_text = element.get_text(strip=True)
                # Handle price ranges (e.g., "$19.99 - $29.99") - take the first price
                if '-' in price_text:
                    price_text = price_text.split('-')[0].strip()
                # Clean currency symbols and commas
                price_text = price_text.replace('$', '').replace(',', '').strip()
                try:
                    return float(price_text)
                except ValueError:
                    logging.debug(f"Could not parse price: {element.get_text(strip=True)}")
                    continue # Try next selector
        return None # Return None if no price found/parsed

    def _get_discount_price(self, item):
        # Look for strikethrough prices or specific discount elements
        # This is highly site-specific and might need adjustment
        discount_element = item.select_one('span.old-price, div.original-price, s') # Example selectors
        if discount_element:
            price_text = discount_element.get_text(strip=True).replace('$', '').replace(',', '').strip()
            try:
                return float(price_text)
            except ValueError:
                logging.debug(f"Could not parse discount price: {discount_element.get_text(strip=True)}")
        return None

    def _get_stock_status(self, item):
        # Look for 'Add to Cart' button or out-of-stock messages
        add_to_cart_button = item.select_one('button[automation-id="addToCartButton"], input[value="Add to Cart"]')
        if add_to_cart_button and not add_to_cart_button.has_attr('disabled'):
            return "In Stock"

        out_of_stock_element = item.select_one('.out-of-stock, .oos-badge') # Example selectors
        if out_of_stock_element:
            return out_of_stock_element.get_text(strip=True) or "Out of Stock"

        # Sometimes availability is in text
        availability_text_element = item.select_one('div.availability, span.stock-status')
        if availability_text_element:
            status = availability_text_element.get_text(strip=True).lower()
            if 'in stock' in status:
                return "In Stock"
            if 'out of stock' in status:
                return "Out of Stock"

        return "Check Website" # Default if status unclear

    def _get_rating(self, item):
        rating_element = item.select_one('i.rating-average, span.rating, [itemprop="ratingValue"]')
        if rating_element:
            rating_text = rating_element.get_text(strip=True).split()[0] # E.g.,