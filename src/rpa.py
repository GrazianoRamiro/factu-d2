from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.common.by import By
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


class RPA:
    def __init__(self):
        options = webdriver.ChromeOptions()
        options.add_argument("start-maximized")
        options.add_argument("disable-infobars")
        options.add_argument("--disable-extensions")

        self.driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=options
        )

    def navigate(self, url):
        self.driver.get(url)

    def find(self, tag, attr, value):
        xpath = f"//{tag}[@{attr}='{value}']"
        element = self.driver.find_element("xpath", xpath)

        if tag == "select":
            return Select(element)
        else:
            return element

    def find_and_click(self, tag, attr, value):
        element = self.find(tag, attr, value)
        element.click()
        self.wait(10)
        return

    def wait(self, time=100):
        return self.driver.implicitly_wait(time)

    def accept_alert(self, timeout=10, accept_text="Confirmar"):
        wait = WebDriverWait(self.driver, timeout)

        try:
            dialog = wait.until(
                lambda d: next(
                    (
                        el
                        for el in d.find_elements(
                            By.CSS_SELECTOR, "div.ui-dialog.ui-front"
                        )
                        if el.is_displayed()
                    ),
                    None,
                )
            )

            btn = dialog.find_element(
                By.XPATH,
                ".//div[contains(@class,'ui-dialog-buttonset')]//button"
                "[normalize-space(.)=$t or .//span[normalize-space(.)=$t]]".replace(
                    "$t", f"'{accept_text}'"
                ),
            )
            self.driver.execute_script("arguments[0].click();", btn)

            wait.until(
                lambda d: all(
                    not o.is_displayed()
                    for o in d.find_elements(By.CSS_SELECTOR, "div.ui-widget-overlay")
                )
            )
            wait.until(lambda d: not dialog.is_displayed())
            return True
        except Exception as e:
            print(f"No alert/dialog accepted after {timeout} seconds: {e}")
            return False
