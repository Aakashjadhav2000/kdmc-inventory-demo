"""Local Chromium smoke test for a fresh seeded synthetic KDMC database."""

from os import environ
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as playwright:
    executable = environ.get("KDMC_CHROMIUM")
    browser = playwright.chromium.launch(**({"executable_path": executable} if executable else {}))
    page = browser.new_page(viewport={"width": 1440, "height": 960})
    page.set_default_timeout(8000)
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.goto(environ.get("KDMC_DEMO_URL", "http://localhost:5173"), wait_until="networkidle")
    expect(page.get_by_role("heading", name="Sign in to KDMC")).to_be_visible()
    page.get_by_role("textbox", name="Employee ID").fill("DEMO-KUPHC")
    page.get_by_label("Password", exact=True).fill(environ["KDMC_DEMO_PASSWORD"])
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_role("heading", name="Overview", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Kalyan Demo UPHC")).to_be_visible()
    directory = page.get_by_role("heading", name="Location directory").locator("../..")
    expect(directory.get_by_text("Dombivali Demo UPHC")).to_have_count(0)
    page.get_by_role("button", name="Dismiss banner").click()
    if screenshot := environ.get("KDMC_SCREENSHOT"):
        page.screenshot(path=Path(screenshot), full_page=True)
    page.get_by_role("navigation").get_by_role("button", name="Inventory", exact=True).click()
    expect(page.get_by_role("table").get_by_text("Paracetamol").first).to_be_visible()
    page.get_by_role("navigation").get_by_role("button", name="Pharmacy", exact=True).click()
    expect(page.get_by_text("Demo Patient One", exact=True)).to_be_visible()
    page.get_by_role("button", name="Select", exact=True).click()
    page.get_by_label("Medicine", exact=True).select_option(label="MED-001 · Paracetamol 500 mg (tablet)")
    page.get_by_label("Quantity in base units").fill("1")
    page.get_by_role("button", name="Confirm free dispense").click()
    expect(page.get_by_text("Dispensed free of charge", exact=False)).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("heading", name="Sign in to KDMC")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload(wait_until="networkidle")
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "mobile layout overflows"
    assert not failures, failures
    browser.close()
    print("Browser smoke passed: sign-in, scoped directory, inventory, free dispense, sign-out, mobile viewport.")
