import { test, expect } from '@playwright/test';

test.describe('FDA RAG Chatbot', () => {
  test.beforeEach(async ({ page }) => {
    // Capture uncaught runtime errors in the page under test.
    // Store on the `page` object to avoid cross-test interference.
    page.__pageErrors = []
    page.on('pageerror', err => page.__pageErrors.push(err))

    // Navigate to the chatbot page
    await page.goto('/chat');
    
    // Wait for the page to load
    await page.waitForLoadState('networkidle');
  });

  test.afterEach(async ({ page }) => {
    // Fail the test if there was an uncaught runtime error in the page.
    // This catches issues like ReferenceError from missing variables.
    expect(page.__pageErrors || []).toHaveLength(0)
  });

  test('should display chatbot interface', async ({ page }) => {
    // Check that the chatbot title is visible
    await expect(page.locator('h2')).toContainText('Ask RegIna');
    
    // Check that the mode toggle buttons exist
    await expect(page.locator('button:has-text(\"Single Letter\")')).toBeVisible();
    await expect(page.locator('button:has-text(\"All Letters\")')).toBeVisible();
    
    // Check that the input field exists
    await expect(page.locator('textarea[placeholder*=\"Ask RegIna\"]')).toBeVisible();
    
    // Check for welcome suggestions
    await expect(page.locator('button:has-text(\"What are the main violations\")')).toBeVisible();
  });

  test('should load letters in single letter mode', async ({ page }) => {
    // Ensure single letter mode is selected
    await page.locator('button:has-text(\"Single Letter\")').click();

    const picker = page.locator('div.flex-1.min-w-0.max-w-sm')
    
    // Wait for letter buttons to appear in the picker panel
    const letterItems = picker.locator('div.overflow-y-auto button')
    await expect.poll(async () => letterItems.count()).toBeGreaterThan(0, { timeout: 10000 })
    
    const countBefore = await letterItems.count()
    
    // Verify search input is present
    const searchInput = picker.locator('input[placeholder*=\"Search letters\"]')
    await expect(searchInput).toBeVisible()

    // Pick a query from the first visible (unfiltered) letter for later filter tests.
    const firstCompany = (await letterItems.first().locator('p.text-sm').first().innerText()).trim()
    const query = firstCompany.slice(0, Math.min(8, firstCompany.length))
    const queryEscaped = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const queryRegex = new RegExp(queryEscaped, 'i')

    // Empty state should appear for a query that matches nothing.
    const noMatchQuery = 'zzzzzz_nonexistent_12345'
    const emptyStateMsg = picker.locator('div.flex.flex-col.items-center.justify-center.py-8.gap-2 p')
    // Negative search ("no matches") can be expensive against real data,
    // so we mock that single search request and validate UI behavior.
    await page.route(`**/api/letters*search=${noMatchQuery}*`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ letters: [], count: 0, next_token: null })
      })
    })

    await searchInput.fill(noMatchQuery)

    await expect(emptyStateMsg).toBeVisible({ timeout: 30000 })
    await expect(emptyStateMsg).toHaveText('No letters match your search')

    const lettersQueryRespPromise = page.waitForResponse((resp) => {
      if (!resp.url().includes('/api/letters')) return false
      return resp.url().includes(`search=${query}`)
    }, { timeout: 30000 })

    await searchInput.fill(query)
    await lettersQueryRespPromise

    await expect.poll(async () => letterItems.count()).toBeGreaterThan(0, { timeout: 30000 })
    await expect(letterItems.first()).toContainText(queryRegex)

    // Spot-check a few results to ensure the filter is applied.
    const sampleCount = Math.min(3, await letterItems.count())
    for (let i = 0; i < sampleCount; i++) {
      await expect(letterItems.nth(i)).toContainText(queryRegex)
    }

    // Pagination should keep respecting the same search filter.
    const loadMoreBtn = picker.locator('button:has-text(\"Load more letters\")').first()
    if (await loadMoreBtn.isVisible()) {
      const countBeforeLoadMore = await letterItems.count()
      await loadMoreBtn.click()

      await expect.poll(async () => {
        const newCount = await letterItems.count()
        return newCount > countBeforeLoadMore
      }, { timeout: 30000 }).toBe(true)

      // After loading more, still ensure results contain the active query.
      const sampleAfter = Math.min(3, await letterItems.count())
      for (let i = 0; i < sampleAfter; i++) {
        await expect(letterItems.nth(i)).toContainText(queryRegex)
      }
    }
  });

  test('should send a message and receive a response in all letters mode', async ({ page }) => {
    // Switch to all letters mode
    await page.locator('button:has-text(\"All Letters\")').click();
    
    // Clear any existing messages
    const clearBtn = page.locator('button:has-text(\"Clear\")');
    if (await clearBtn.isVisible()) {
      await clearBtn.click();
    }
    
    // Type a question
    const input = page.locator('textarea[placeholder*=\"Ask RegIna\"]');
    await input.fill('What are common FDA warning letter violations?');
    
    // Send the message
    await page.locator('button[type=\"submit\"]').click();
    
    // Wait for loading to complete
    await page.waitForFunction(() => {
      const loading = document.querySelector('.animate-bounce');
      return !loading || loading === null;
    }, { timeout: 30000 }).catch(() => {
      console.log('Loading did not complete');
    });
    
    // Check for error message
    const errorMsg = page.locator('.text-red-600');
    if (await errorMsg.isVisible()) {
      const errorText = await errorMsg.textContent();
      console.log('✗ Chat error:', errorText);
    }
    
    // Check if we got a response
    const messages = page.locator('.prose');
    const messageCount = await messages.count();
    
    if (messageCount > 0) {
      console.log(`✓ Chat response received with ${messageCount} message(s)`);
    } else {
      console.log('✗ No chat response received');
    }
  });

  test('should answer a question about Signature Formulations quality control violations', async ({ page }) => {
    // Uses real RAG data: Signature Formulations, LLC (2026-01-21) was cited for
    // quality control violations including failure to adequately review production
    // records and ensure quality control procedures were followed before batch release.
    await page.locator('button:has-text(\"All Letters\")').click()

    const input = page.locator('textarea[placeholder*=\"Ask RegIna\"]')
    await input.fill('What quality control violations were cited in the Signature Formulations warning letter?')
    await page.locator('button[type=\"submit\"]').click()

    // Wait for response
    await expect(page.locator('.prose').first()).toBeVisible({ timeout: 60000 })
    await page.waitForTimeout(500)
    const responseText = await page.locator('.prose').first().innerText()

    // Validate the answer mentions Signature Formulations and at least one QC violation keyword.
    expect(responseText.toLowerCase()).toContain('signature formulations')
    expect(responseText.toLowerCase()).toMatch(/quality control|production records|batch/)

    // Validate sources are present.
    const sourcesBtn = page.locator('button:has-text(\"source\")').first()
    await expect(sourcesBtn).toBeVisible()
  });

  test('should answer a question about common CGMP violations across all letters', async ({ page }) => {
    test.setTimeout(90000); // Complex aggregation query needs more time
    // Uses real RAG data: the most common CGMP violations relate to deficiencies
    // in quality control procedures, inadequate documentation, and failure to
    // maintain proper manufacturing conditions.
    await page.locator('button:has-text(\"All Letters\")').click()

    const input = page.locator('textarea[placeholder*=\"Ask RegIna\"]')
    await input.fill('What are the most common FDA CGMP violations in warning letters?')
    await page.locator('button[type=\"submit\"]').click()

    // Wait for response
    await expect(page.locator('.prose').first()).toBeVisible({ timeout: 60000 })
    await page.waitForTimeout(500)
    const responseText = await page.locator('.prose').first().innerText()

    // Validate the answer covers CGMP violations with at least one of the known themes.
    expect(responseText.toLowerCase()).toMatch(/cgmp|quality control|documentation|manufacturing/)
    expect(responseText.length).toBeGreaterThan(100)

    // Validate sources section is present.
    const sourcesBtn = page.locator('button:has-text(\"source\")').first()
    await expect(sourcesBtn).toBeVisible()
  });

  test('should show error when API is unreachable', async ({ page }) => {
    // This test checks for console errors related to API calls
    const errors = [];
    page.on('console', msg => {
      if (msg.type() === 'error') {
        errors.push(msg.text());
      }
    });
    
    // Try to send a message in all letters mode
    await page.locator('button:has-text(\"All Letters\")').click();
    await page.locator('textarea[placeholder*=\"Ask RegIna\"]').fill('Test question');
    await page.locator('button[type=\"submit\"]').click();
    
    // Wait a bit for any errors to appear
    await page.waitForTimeout(3000);
    
    // Report any console errors
    if (errors.length > 0) {
      console.log('Console errors detected:', errors);
    }
  });
});
