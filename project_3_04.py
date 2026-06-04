import os
import time
import logging
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse, parse_qs, urlencode

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from bs4 import BeautifulSoup
import pandas as pd

class GuildLogHandler(logging.Handler):
    def __init__(self, text_widget: scrolledtext.ScrolledText):
        super().__init__()
        self.text_widget = text_widget

    def emit(self, record):
        msg = self.format(record)
        def append():
            self.text_widget.configure(state='normal')
            self.text_widget.insert(tk.END, msg + '\n')
            self.text_widget.see(tk.END)
            self.text_widget.configure(state='disabled')
        self.text_widget.after(0, append)


class UniversalSeleniumEngine:
    """موتور قدرتمند استخراج با شبیه‌ساز مرورگر واقعی برای دور زدن کپچا و کلودفلر"""
    
    HEURISTIC_CONTAINERS = [
        'div[data-component-type="s-search-result"]', 'div.s-result-item', 
        "article", 'div[class*="product" i]', 'div[class*="item" i]', 'div[class*="card" i]'
    ]
    
    HEURISTIC_TITLES = ['h2 a', 'h2', 'h3', 'span.a-size-base-plus', 'a[class*="title" i]']
    HEURISTIC_PRICES = ['span.a-price span.a-offscreen', 'span.a-price', 'span[class*="price" i]', '.price']
    HEURISTIC_DESCS = ['div.a-section', 'p[class*="description" i]']

    def __init__(self, delay: float = 3.0):
        self.delay = delay
        self.driver = None

    def init_driver(self):
        """راه‌اندازی مرورگر کروم مخفی با ویژگی‌های ضد ردیابی"""
        chrome_options = Options()
        

        chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
        chrome_options.add_experimental_option('useAutomationExtension', False)
        chrome_options.add_argument("--start-maximized")
        chrome_options.add_argument("--disable-gpu")
        chrome_options.add_argument("--incognito") 
        
        chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        
        self.driver = webdriver.Chrome(options=chrome_options)
        
        self.driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        })

    def fetch_page_html(self, url: str) -> Optional[str]:
        try:
            if not self.driver:
                self.init_driver()
                
            logging.info("Opening browser session...")
            self.driver.get(url)
            
            time.sleep(self.delay)
            self.driver.execute_script("window.scrollTo(0, 400);")
            time.sleep(1)
            
            html = self.driver.page_source
            
            if "To discuss automated access" in html or "captcha" in html.lower():
                logging.error("❌ Amazon still basic-blocked us. Please solve the CAPTCHA on the opened browser manually if it appears!")

                time.sleep(5) 
                html = self.driver.page_source 
                
            return html
        except Exception as e:
            logging.error(f"❌ Selenium failed to load page: {str(e)}")
            return None

    def close_driver(self):
        if self.driver:
            self.driver.quit()
            self.driver = None

    def _clean_text(self, text: str) -> str:
        return " ".join(text.split()).strip() if text else "N/A"

    def extract_field(self, element: BeautifulSoup, selectors: List[str], custom_selector: Optional[str] = None) -> str:
        if custom_selector:
            found = element.select_one(custom_selector)
            if found: return self._clean_text(found.get_text())

        for selector in selectors:
            found = element.select_one(selector)
            if found:
                txt = self._clean_text(found.get_text())
                if txt and txt != "N/A": return txt
        return "N/A"

    def extract_link(self, element: BeautifulSoup, base_url: str, custom_selector: Optional[str] = None) -> str:
        href = None
        if custom_selector:
            found = element.select_one(custom_selector)
            if found and found.has_attr('href'): href = found['href']
        
        if not href:
            anchors = element.select('h2 a, a.a-link-normal')
            if not anchors: anchors = element.find_all('a', href=True)
            for a in anchors:
                if a.has_attr('href') and not a['href'].startswith(('javascript:', '#', '/gp/')):
                    href = a['href']
                    break

        if href: return urljoin(base_url, href.strip())
        return "N/A"

    def parse_html(self, html: str, base_url: str, custom_selectors: Dict[str, str]) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        extracted_items = []

        containers = []
        if custom_selectors.get('item'):
            containers = soup.select(custom_selectors['item'])
        
        if not containers:
            for rule in self.HEURISTIC_CONTAINERS:
                containers = soup.select(rule)
                if containers and len(containers) >= 2:
                    logging.info(f"🎯 Auto-detected pattern: '{rule}' (Found {len(containers)} rows)")
                    break

        if containers:
            for item in containers:
                try:
                    title = self.extract_field(item, self.HEURISTIC_TITLES, custom_selectors.get('title'))
                    price = self.extract_field(item, self.HEURISTIC_PRICES, custom_selectors.get('price'))
                    desc = self.extract_field(item, self.HEURISTIC_DESCS, custom_selectors.get('desc'))
                    link = self.extract_link(item, base_url, custom_selectors.get('link'))

                    if title == "N/A" and price == "N/A":
                        continue

                    extracted_items.append({
                        "Title/Name": title,
                        "Price": price,
                        "Description": desc,
                        "URL": link
                    })
                except Exception:
                    continue
        return extracted_items

    def generate_page_url(self, base_url: str, page_num: int) -> str:
        if page_num == 1: return base_url
        parsed_url = urlparse(base_url)
        query_params = parse_qs(parsed_url.query)
        query_params['page'] = [str(page_num)]
        query_params['ref'] = [f"sr_pg_{page_num}"]
        new_query = urlencode(query_params, doseq=True)
        return parsed_url._replace(query=new_query).geturl()


class FreelanceScraperGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Universal Commercial Scraper v3.0 (Selenium Engine)")
        self.root.geometry("700x640")
        
        self.engine = UniversalSeleniumEngine()
        self._create_layout()
        self._hook_logging()

    def _create_layout(self):
        main_container = ttk.Frame(self.root, padding="15")
        main_container.pack(fill=tk.BOTH, expand=True)

        input_card = ttk.LabelFrame(main_container, text=" Configuration ", padding="10")
        input_card.pack(fill=tk.X, pady=5)

        ttk.Label(input_card, text="Target Website URL:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.url_entry = ttk.Entry(input_card, width=60)
        self.url_entry.grid(row=0, column=1, columnspan=2, sticky=tk.EW, pady=5, padx=5)
        self.url_entry.insert(0, "") 

        ttk.Label(input_card, text="Pages to Extract:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.pages_spin = ttk.Spinbox(input_card, from_=1, to=100, width=8)
        self.pages_spin.grid(row=1, column=1, sticky=tk.W, pady=5, padx=5)
        self.pages_spin.set(1)

        expert_card = ttk.LabelFrame(main_container, text=" Custom CSS Selectors (Optional - Auto Detect Active) ", padding="10")
        expert_card.pack(fill=tk.X, pady=5)

        fields = [
            ("Item Container:", "item", "Auto-Detect Core"),
            ("Title Element:", "title", "Auto-Detect Core"),
            ("Price Element:", "price", "Auto-Detect Core"),
            ("Description:", "desc", "Auto-Detect Core"),
            ("Product Link:", "link", "Auto-Detect Core")
        ]
        
        self.selector_entries = {}
        for idx, (label, key, placeholder) in enumerate(fields):
            ttk.Label(expert_card, text=label).grid(row=idx, column=0, sticky=tk.W, pady=2)
            ent = ttk.Entry(expert_card, width=45)
            ent.grid(row=idx, column=1, sticky=tk.EW, pady=2, padx=5)
            ttk.Label(expert_card, text=placeholder, font=('Segoe UI', 8), foreground='gray').grid(row=idx, column=2, sticky=tk.W)
            self.selector_entries[key] = ent

        status_card = ttk.Frame(main_container)
        status_card.pack(fill=tk.X, pady=5)

        self.status_lbl = ttk.Label(status_card, text="System Core Ready", font=('Segoe UI', 10, 'bold'), foreground='#2e7d32')
        self.status_lbl.pack(anchor=tk.W)

        self.progress = ttk.Progressbar(main_container, orient="horizontal", mode="determinate")
        self.progress.pack(fill=tk.X, pady=5)

        ttk.Label(main_container, text="Live Operation Terminal Log:").pack(anchor=tk.W)
        self.log_terminal = scrolledtext.ScrolledText(main_container, height=12, state='disabled', font=('Consolas', 9), background='#1e1e1e', foreground='#d4d4d4')
        self.log_terminal.pack(fill=tk.BOTH, expand=True, pady=5)

        self.start_btn = ttk.Button(main_container, text="⚡ Run Browser-Based Extraction Engine", command=self.start_async_scraping)
        self.start_btn.pack(pady=5, fill=tk.X)

    def _hook_logging(self):
        handler = GuildLogHandler(self.log_terminal)
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(handler)

    def start_async_scraping(self):
        url = self.url_entry.get().strip()
        if not url.startswith(("http://", "https://")):
            messagebox.showerror("Error", "Valid URL required.")
            return

        self.start_btn.config(state=tk.DISABLED)
        self.status_lbl.config(text="Launching Browser Engine...", foreground="#e65100")
        
        custom_selectors = {k: v.get().strip() for k, v in self.selector_entries.items() if v.get().strip()}
        
        worker = threading.Thread(target=self._threading_worker, args=(url, int(self.pages_spin.get()), custom_selectors), daemon=True)
        worker.start()

    def _threading_worker(self, url: str, total_pages: int, custom_selectors: Dict[str, str]):
        all_data = []
        base_domain = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        
        try:
            for p in range(1, total_pages + 1):
                current_target = self.engine.generate_page_url(url, p)
                logging.info(f"🌐 Loading Page {p}: {current_target}")
                
                self.root.after(0, lambda pct=(p/total_pages)*100, page=p: self._update_ui_progress(pct, page, total_pages))

                html = self.engine.fetch_page_html(current_target)
                if html:
                    page_items = self.engine.parse_html(html, base_domain, custom_selectors)
                    logging.info(f"✅ Successfully parsed {len(page_items)} products from page {p}")
                    all_data.extend(page_items)
                    
                if p < total_pages:
                    time.sleep(2)
        finally:
            self.engine.close_driver()

        self.root.after(0, lambda: self._finalize_output(all_data))

    def _update_ui_progress(self, percent: float, current: int, total: int):
        self.progress["value"] = percent
        self.status_lbl.config(text=f"Extracting page {current} of {total}...", foreground="#e65100")

    def _finalize_output(self, data: List[Dict[str, Any]]):
        self.start_btn.config(state=tk.NORMAL)
        self.status_lbl.config(text="Done", foreground="#2e7d32")
        
        if not data:
            messagebox.showwarning("Warning", "0 items collected. Amazon completely blocked the browser connection or required captcha.")
            return

        df = pd.DataFrame(data)
        file_path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel Files", "*.xlsx")])
        if file_path:
            df.to_excel(file_path, index=False)
            messagebox.showinfo("Success", f"Data Saved! Total: {len(df)}")


if __name__ == "__main__":
    root = tk.Tk()
    app = FreelanceScraperGUI(root)
    root.mainloop()
