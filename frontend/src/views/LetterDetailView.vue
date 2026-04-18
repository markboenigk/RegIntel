<template>
  <div class="flex flex-col h-full overflow-hidden bg-background-light dark:bg-background-dark text-slate-900 dark:text-slate-100 font-display">
    <!-- Scrollable content -->
    <div class="flex-1 overflow-y-auto min-h-0">
      <div class="w-full max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div v-if="loading" class="text-center py-12 text-slate-500">Loading document details...</div>
      <div v-else-if="error" class="text-center py-12 text-accent-alert">{{ error }}</div>
      <div v-else-if="letter">
        <!-- Breadcrumbs -->
        <nav aria-label="Breadcrumb" class="flex mb-4 text-sm text-slate-500">
          <ol class="inline-flex items-center space-x-2">
            <li class="inline-flex items-center">
              <router-link to="/" class="hover:text-primary flex items-center">
                <span class="material-symbols-outlined text-[18px] mr-1">home</span>
                Dashboard
              </router-link>
            </li>
            <li><span class="text-slate-400">/</span></li>
            <li><span class="text-slate-400">Warning Letters</span></li>
            <li><span class="text-slate-400">/</span></li>
            <li aria-current="page" class="text-primary font-medium truncate max-w-[12rem]">{{ letter.company_name || route.params.id }}</li>
          </ol>
        </nav>

        <!-- Summary strip: company, issue date, office, repeat badge, one-line key violation -->
        <div class="flex flex-wrap items-center gap-x-4 gap-y-2 py-3 px-4 mb-6 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/50 text-sm">
          <span class="font-semibold text-slate-900 dark:text-white">{{ letter.company_name || 'Unknown' }}</span>
          <span class="text-slate-400">·</span>
          <span class="text-slate-600 dark:text-slate-300">{{ letter.letter_issue_date || letter.posted_date || '—' }}</span>
          <span class="text-slate-400">·</span>
          <span class="text-slate-600 dark:text-slate-300">{{ letter.issuing_office || 'FDA' }}</span>
          <span v-if="isRepeatOffender" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900/40 text-amber-800 dark:text-amber-200 text-xs font-medium">
            <span class="material-symbols-outlined text-[14px]">replay</span>
            Repeat offender
          </span>
          <span v-if="oneLineKeyViolation" class="w-full mt-1 text-slate-600 dark:text-slate-400 border-l-2 border-primary pl-3 truncate max-w-3xl" :title="oneLineKeyViolation">{{ oneLineKeyViolation }}</span>
        </div>

        <!-- Copy brief + Tabs -->
        <div class="flex flex-wrap items-center justify-between gap-4 mb-4">
          <div class="flex border-b border-slate-200 dark:border-slate-700">
            <button
              v-for="tab in tabs"
              :key="tab.id"
              @click="activeTab = tab.id"
              :class="[
                'px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors',
                activeTab === tab.id
                  ? 'border-primary text-primary dark:text-white'
                  : 'border-transparent text-slate-500 hover:text-slate-700 dark:hover:text-slate-300'
              ]"
            >
              {{ tab.label }}
            </button>
          </div>
          <button
            @click="copyBrief"
            :disabled="!letter.executive_summary || copyingBrief"
            class="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-sm font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors disabled:opacity-50"
          >
            <span class="material-symbols-outlined text-[18px]">content_copy</span>
            Copy brief
          </button>
        </div>

        <!-- Document Grid Layout -->
        <div class="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          <article class="lg:col-span-9 bg-surface dark:bg-slate-800 rounded-xl shadow-sm border border-slate-200 dark:border-slate-700 overflow-hidden">
            <div class="p-8 pt-6">
              <!-- Tab: Overview -->
              <div v-show="activeTab === 'overview'" class="space-y-8">
                <section v-if="letter.executive_summary">
                  <div class="flex items-center gap-2 mb-4">
                    <span class="w-1 h-6 bg-primary rounded-full"></span>
                    <h2 class="text-xl font-bold text-slate-900 dark:text-white uppercase tracking-wide text-sm">Executive Summary</h2>
                  </div>
                  <p class="text-slate-700 dark:text-slate-300 leading-relaxed text-lg whitespace-pre-line">
                    {{ letter.executive_summary }}
                  </p>
                </section>
                <section v-if="hasCoreFacts">
                  <div class="flex items-center gap-2 mb-4">
                    <span class="w-1 h-6 bg-primary rounded-full"></span>
                    <h2 class="text-xl font-bold text-slate-900 dark:text-white uppercase tracking-wide text-sm">Key Facts</h2>
                  </div>
                  <dl class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                    <template v-for="(val, key) in coreFactsDisplay" :key="key">
                      <dt class="text-slate-500 font-medium">{{ formatLabel(key) }}</dt>
                      <dd class="text-slate-800 dark:text-slate-200">{{ val }}</dd>
                    </template>
                  </dl>
                </section>
                <p v-if="!letter.executive_summary && !hasCoreFacts" class="text-slate-500">No overview content available.</p>
              </div>

              <!-- Tab: Violations -->
              <div v-show="activeTab === 'violations'" class="mb-10">
                <section v-if="normalizedViolations.length">
                <div class="flex items-center gap-2 mb-6">
                  <span class="w-1 h-6 bg-primary rounded-full"></span>
                  <h2 class="text-xl font-bold text-slate-900 dark:text-white uppercase tracking-wide text-sm">Violations</h2>
                </div>

                <article v-for="(v, idx) in normalizedViolations" :key="idx" class="mb-4 group border border-slate-200 dark:border-slate-700 rounded-lg p-4">
                  <h3 class="text-sm font-semibold text-primary dark:text-white flex flex-wrap items-baseline gap-x-3 gap-y-1 min-w-0 mb-2">
                    <span class="text-secondary opacity-60 font-sans text-sm font-normal flex-shrink-0">{{ String(idx + 1).padStart(2, '0') }}.</span>
                    <span class="break-words min-w-0">{{ violationTitles[idx] }}</span>
                  </h3>

                  <!-- FDA observation only when it adds something (not a repeat of the title); show extra detail only when observation = title + more -->
                  <div v-if="!observationRedundant(v.violations, violationTitles[idx])" class="bg-slate-50 dark:bg-slate-900/50 p-4 rounded-lg border-l-4 border-secondary min-w-0">
                    <p class="mono-text text-xs text-secondary font-bold mb-2 uppercase tracking-wider">FDA observation</p>
                    <p class="text-slate-800 dark:text-slate-200 font-medium italic whitespace-pre-line break-words">
                      {{ observationExtraOnly(v.violations, violationTitles[idx]) ?? v.violations }}
                    </p>
                  </div>
                </article>
                </section>
                <p v-else class="text-slate-500">No violations data.</p>
              </div>

              <!-- Tab: Actions -->
              <div v-show="activeTab === 'actions'" class="mb-10">
                <section v-if="hasActionsContent">
                  <div class="flex items-center gap-2 mb-6">
                    <span class="w-1 h-6 bg-primary rounded-full"></span>
                    <h2 class="text-xl font-bold text-slate-900 dark:text-white uppercase tracking-wide text-sm">Actions & Enforcement</h2>
                  </div>

                  <div class="bg-slate-50 dark:bg-slate-900/50 p-6 rounded-lg border border-slate-200 dark:border-slate-700">
                    <p class="mono-text text-xs text-secondary font-bold mb-4 uppercase tracking-wider">Consolidated across this letter</p>
                    <div v-for="field in consolidatedActionFields" :key="field.key" class="text-slate-600 dark:text-slate-400 leading-relaxed mb-4">
                      <strong>{{ field.label }}:</strong>
                      <ul v-if="field.items.length > 1" class="mt-2 list-disc list-inside space-y-1">
                        <li v-for="(item, i) in field.items" :key="`${field.key}-${i}`">{{ item }}</li>
                      </ul>
                      <span v-else class="whitespace-pre-line"> {{ field.items[0] }}</span>
                    </div>
                  </div>
                </section>
                <p v-else class="text-slate-500">No actions/enforcement data.</p>
              </div>

              <!-- Tab: Citations -->
              <div v-show="activeTab === 'citations'" class="mb-10">
                <section v-if="hasCitations">
                  <h3 class="serif-title text-2xl font-bold text-primary dark:text-white mb-1">Citations</h3>
                  <p class="text-sm text-slate-500 dark:text-slate-400 mb-4">
                    21 CFR = regulations (Code of Federal Regulations). FD&C Act = statute (Food, Drug, and Cosmetic Act).
                  </p>
                  <!-- 21 CFR (regulations) -->
                  <div v-if="uniqueCfrCitations.length" class="mb-5">
                    <p class="text-xs font-semibold text-slate-400 uppercase mb-2">21 CFR (regulations)</p>
                    <div class="flex flex-wrap gap-2">
                      <span v-for="(c, i) in uniqueCfrCitations" :key="'cfr-' + i" class="inline-flex items-center px-2.5 py-0.5 rounded text-xs font-medium bg-slate-100 text-slate-800 dark:bg-slate-700 dark:text-slate-300 mono-text">
                        {{ formatCfrCitation(c) }}
                      </span>
                    </div>
                  </div>
                  <!-- FD&C Act (statute) -->
                  <div v-if="uniqueFdcActSections.length">
                    <p class="text-xs font-semibold text-slate-400 uppercase mb-2">FD&C Act (statute)</p>
                    <div class="flex flex-wrap gap-2">
                      <span v-for="(s, i) in uniqueFdcActSections" :key="'fdc-' + i" class="inline-flex items-center px-2.5 py-0.5 rounded text-xs font-medium bg-slate-100 text-slate-800 dark:bg-slate-700 dark:text-slate-300 mono-text">
                        {{ s }}
                      </span>
                    </div>
                  </div>
                </section>
                <p v-else class="text-slate-500">No citations data.</p>
              </div>

              <!-- Tab: Products -->
              <div v-show="activeTab === 'products'" class="mb-10">
                <section v-if="hasProductsContent">
                  <div class="flex items-center gap-2 mb-6">
                    <span class="w-1 h-6 bg-primary rounded-full"></span>
                    <h2 class="text-xl font-bold text-slate-900 dark:text-white uppercase tracking-wide text-sm">Products</h2>
                  </div>

                  <!-- Normalized Names -->
                  <div v-if="arrayHasItems(letter.product_names_normalized)" class="mb-5 border border-slate-200 dark:border-slate-700 rounded-lg p-5 bg-slate-50 dark:bg-slate-800/30">
                    <h3 class="text-xs font-bold text-secondary uppercase tracking-wider mb-3">Normalized Generic Names</h3>
                    <ul class="list-disc list-inside space-y-1 text-slate-700 dark:text-slate-300">
                      <li v-for="(name, i) in letter.product_names_normalized" :key="'nn-'+i">{{ formatProductName(name) }}</li>
                    </ul>
                  </div>

                  <!-- Types -->
                  <div v-if="arrayHasItems(letter.product_types)" class="mb-5 border border-slate-200 dark:border-slate-700 rounded-lg p-5 bg-slate-50 dark:bg-slate-800/30">
                    <h3 class="text-xs font-bold text-secondary uppercase tracking-wider mb-3">Product Types</h3>
                    <div class="flex flex-wrap gap-2">
                       <span v-for="(pt, i) in letter.product_types" :key="'pt-'+i" class="px-2.5 py-1 rounded text-sm bg-primary/10 text-primary dark:bg-primary/20 font-medium uppercase tracking-wide">{{ pt }}</span>
                    </div>
                  </div>

                  <!-- Extracted Names -->
                  <div v-if="arrayHasItems(letter.product_names)" class="mb-5 border border-slate-200 dark:border-slate-700 rounded-lg p-5 bg-slate-50 dark:bg-slate-800/30">
                    <h3 class="text-xs font-bold text-secondary uppercase tracking-wider mb-3">Original Extracted Names</h3>
                    <ul class="list-disc list-inside space-y-1 text-slate-700 dark:text-slate-300">
                      <li v-for="(name, i) in letter.product_names" :key="'pn-'+i">
                        <span v-if="name.toLowerCase() === '(b)(4)'" class="inline-flex items-center gap-1.5 text-slate-500 italic">
                          <span class="material-symbols-outlined text-[14px]">visibility_off</span>
                          FDA Redacted (b)(4) - Trade Secret
                        </span>
                        <span v-else>{{ formatProductName(name) }}</span>
                      </li>
                    </ul>
                  </div>

                  <!-- Pharmacologic Classes -->
                  <div v-if="arrayHasItems(letter.pharm_classes)" class="mb-5 border border-slate-200 dark:border-slate-700 rounded-lg p-5 bg-slate-50 dark:bg-slate-800/30">
                    <h3 class="text-xs font-bold text-secondary uppercase tracking-wider mb-3">Pharmacologic Classes</h3>
                    <ul class="list-disc list-inside space-y-1 text-slate-700 dark:text-slate-300">
                      <li v-for="(pc, i) in letter.pharm_classes" :key="'pc-'+i">{{ pc }}</li>
                    </ul>
                  </div>

                  <!-- Identifiers -->
                  <div v-if="arrayHasItems(letter.product_ids)" class="mb-5 border border-slate-200 dark:border-slate-700 rounded-lg p-5 bg-slate-50 dark:bg-slate-800/30">
                    <h3 class="text-xs font-bold text-secondary uppercase tracking-wider mb-3">Identifiers</h3>
                    <div class="flex flex-wrap gap-2">
                      <span v-for="(pid, i) in letter.product_ids" :key="'id-'+i" class="px-2 py-0.5 rounded text-xs mono-text bg-slate-200 dark:bg-slate-700 text-slate-800 dark:text-slate-200">{{ pid }}</span>
                    </div>
                  </div>

                </section>
                <p v-else class="text-slate-500">No product data available.</p>
              </div>

              <!-- Tab: Ask RegIna -->
              <div v-show="activeTab === 'ask'" class="mb-10" style="height: min(78vh, 760px);">
                <ChatPanel :letter-id="String(route.params.id)" :embedded="true" />
              </div>

              <!-- Tab: Source -->
              <div v-show="activeTab === 'source'" class="mb-10">
                <h3 class="serif-title text-2xl font-bold text-primary dark:text-white mb-4">Source</h3>
                <a
                  v-if="sourceLetterUrl"
                  :href="sourceLetterUrl"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="inline-flex items-center gap-2 px-4 py-3 rounded-lg bg-slate-100 dark:bg-slate-700 text-slate-800 dark:text-slate-200 font-medium hover:bg-slate-200 dark:hover:bg-slate-600 transition-colors"
                >
                  <span class="material-symbols-outlined">open_in_new</span>
                  View full letter on FDA.gov
                </a>
                <p v-else class="text-slate-500">No source URL available.</p>
              </div>

            </div>
          </article>

          <!-- RIGHT COLUMN: Sidebar / Metadata (3 cols) -->
          <aside class="lg:col-span-3 space-y-6">
            <!-- Key Metadata Card -->
            <div class="bg-white dark:bg-slate-800 rounded-xl shadow-sm border border-slate-200 dark:border-slate-700 p-6">
              <div class="flex items-center justify-between mb-4 border-b border-slate-100 dark:border-slate-700 pb-2">
                <h4 class="text-sm font-bold text-slate-900 dark:text-white uppercase tracking-wider">Case Metadata</h4>
                <span class="material-symbols-outlined text-slate-400 text-[20px]">info</span>
              </div>
              
              <div class="space-y-5">
                <div>
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Entity</p>
                  <p class="text-sm font-medium text-primary dark:text-white">{{ letter.company_name || 'Unknown' }}</p>
                  <p v-if="letter.facility_address" class="text-xs text-slate-500 mt-0.5">{{ letter.facility_address }}</p>
                </div>
                
                <div v-if="letter.facility_fei_number || letter.fei_number">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">FEI Number</p>
                  <div class="flex items-center gap-2">
                    <span class="mono-text text-sm bg-slate-100 dark:bg-slate-700 px-2 py-1 rounded text-slate-700 dark:text-slate-200">{{ letter.facility_fei_number || letter.fei_number }}</span>
                  </div>
                </div>
                <div v-if="letter.duns_number">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">DUNS Number</p>
                  <p class="mono-text text-sm text-slate-700 dark:text-slate-300">{{ letter.duns_number }}</p>
                </div>
                <div v-if="letter.is_repeat_violation !== undefined && letter.is_repeat_violation !== null">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Repeat Violation</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.is_repeat_violation ? 'Yes' : 'No' }}</p>
                </div>
                <div v-if="letter.prior_warning_letters_count !== undefined && letter.prior_warning_letters_count !== null">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Prior Warning Letters Count</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.prior_warning_letters_count }}</p>
                </div>
                <div v-if="letter.prior_consent_decree !== undefined && letter.prior_consent_decree !== null && letter.prior_consent_decree !== ''">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Prior Consent Decree</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ typeof letter.prior_consent_decree === 'boolean' ? (letter.prior_consent_decree ? 'Yes' : 'No') : letter.prior_consent_decree }}</p>
                </div>
                <div v-if="letter.inspection_type">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Inspection Type</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.inspection_type }}</p>
                </div>
                <div v-if="letter.inspection_program">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Inspection Program</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.inspection_program }}</p>
                </div>
                <div v-if="letter.import_alert_status">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Import Alert Status</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.import_alert_status }}</p>
                </div>
                <div v-if="arrayHasItems(letter.product_names)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Product Names</p>
                  <div class="flex flex-wrap gap-1.5">
                    <span v-for="(p, i) in letter.product_names" :key="i" class="px-2 py-0.5 rounded text-xs bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-300">{{ p }}</span>
                  </div>
                </div>
                
                <div class="grid grid-cols-2 gap-4">
                  <div v-if="letter.inspection_start_date">
                    <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Inspection Start</p>
                    <p class="mono-text text-sm text-slate-700 dark:text-slate-300">{{ letter.inspection_start_date }}</p>
                  </div>
                  <div v-if="letter.inspection_end_date">
                    <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Inspection End</p>
                    <p class="mono-text text-sm text-slate-700 dark:text-slate-300">{{ letter.inspection_end_date }}</p>
                  </div>
                </div>
                
                <div>
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Issuing Office</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.issuing_office || 'FDA' }}</p>
                </div>
                
                <div v-if="letter.posted_date">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Posted Date</p>
                  <p class="text-sm text-slate-700 dark:text-slate-300">{{ letter.posted_date }}</p>
                </div>
              </div>
            </div>

            <!-- Case details (prior refs, guidance, failures, etc.) -->
            <div v-if="hasCaseDetailsSidebar" class="bg-white dark:bg-slate-800 rounded-xl shadow-sm border border-slate-200 dark:border-slate-700 p-6">
              <div class="flex items-center justify-between mb-4 border-b border-slate-100 dark:border-slate-700 pb-2">
                <h4 class="text-sm font-bold text-slate-900 dark:text-white uppercase tracking-wider">Case Details</h4>
              </div>
              <div class="space-y-4 text-sm">
                <div v-if="arrayHasItems(letter.prior_violation_references)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Prior Violation References</p>
                  <div class="flex flex-wrap gap-1.5">
                    <span v-for="(ref, i) in letter.prior_violation_references" :key="i" class="px-2 py-0.5 rounded text-xs bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-300">{{ ref }}</span>
                  </div>
                </div>
                <div v-if="arrayHasItems(letter.prior_warning_letter_dates)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Prior Warning Letter Dates</p>
                  <div class="flex flex-wrap gap-1.5">
                    <span v-for="(d, i) in letter.prior_warning_letter_dates" :key="i" class="px-2 py-0.5 rounded text-xs bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-300 mono-text">{{ d }}</span>
                  </div>
                </div>
                <div v-if="arrayHasItems(letter.cited_guidance_documents)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Cited Guidance Documents</p>
                  <ul class="text-slate-700 dark:text-slate-300 list-disc list-inside space-y-0.5">
                    <li v-for="(doc, i) in letter.cited_guidance_documents" :key="i">{{ doc }}</li>
                  </ul>
                </div>
                <div v-if="arrayHasItems(letter.technical_failure_details)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Technical Failure Details</p>
                  <ul class="text-slate-700 dark:text-slate-300 list-disc list-inside space-y-0.5">
                    <li v-for="(item, i) in letter.technical_failure_details" :key="i">{{ item }}</li>
                  </ul>
                </div>
                <div v-if="arrayHasItems(letter.contamination_types)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Contamination Types</p>
                  <div class="flex flex-wrap gap-1.5">
                    <span v-for="(c, i) in letter.contamination_types" :key="i" class="px-2 py-0.5 rounded text-xs bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-300">{{ c }}</span>
                  </div>
                </div>
                <div v-if="arrayHasItems(letter.oos_oot_results)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">OOS / OOT Results</p>
                  <ul class="text-slate-700 dark:text-slate-300 list-disc list-inside space-y-0.5">
                    <li v-for="(r, i) in letter.oos_oot_results" :key="i">{{ r }}</li>
                  </ul>
                </div>
                <div v-if="arrayHasItems(letter.enforcement_escalation_indicators)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Enforcement Escalation Indicators</p>
                  <ul class="text-slate-700 dark:text-slate-300 list-disc list-inside space-y-0.5">
                    <li v-for="(e, i) in letter.enforcement_escalation_indicators" :key="i">{{ e }}</li>
                  </ul>
                </div>
                <div v-if="arrayHasItems(letter.form_483_history)">
                  <p class="text-xs font-semibold text-slate-400 uppercase mb-1">Form 483 History</p>
                  <ul class="text-slate-700 dark:text-slate-300 list-disc list-inside space-y-0.5">
                    <li v-for="(h, i) in letter.form_483_history" :key="i">{{ h }}</li>
                  </ul>
                </div>
              </div>
            </div>

          </aside>
        </div>

      </div>
      </div>
    </div>

    <!-- Toast -->
    <div v-if="toastMessage" class="fixed bottom-6 right-8 px-4 py-2 rounded-lg bg-slate-800 dark:bg-slate-700 text-white text-sm font-medium shadow-lg z-50 flex items-center gap-2">
      <span class="material-symbols-outlined text-[18px]">check_circle</span>
      {{ toastMessage }}
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useApi } from '../composables/useApi'
import ChatPanel from '../components/chat/ChatPanel.vue'

const route = useRoute()
const { fetchLetterDetail } = useApi()

const letter = ref(null)
const loading = ref(true)
const error = ref(null)
const toastMessage = ref('')
const copyingBrief = ref(false)
const activeTab = ref('overview')

const tabs = [
  { id: 'overview', label: 'Overview' },
  { id: 'violations', label: 'Violations' },
  { id: 'actions', label: 'Actions' },
  { id: 'citations', label: 'Citations' },
  { id: 'products', label: 'Products' },
  { id: 'ask', label: 'Ask RegIna' },
  { id: 'source', label: 'Source' }
]

const isRepeatOffender = computed(() => {
  const l = letter.value
  if (!l) return false
  if (l.is_repeat_violation === true) return true
  if (typeof l.is_repeat_violation === 'string' && l.is_repeat_violation.trim().toLowerCase() === 'true') return true
  const n = l.prior_warning_letters_count
  return typeof n === 'number' && n > 0
})

// Summary strip: show subject (violation category) or violation count — never the full observation text (avoids duplicate with Violations tab) and no truncation/ellipsis.
const SUMMARY_STRIP_SUBJECT_MAX_LEN = 60
const oneLineKeyViolation = computed(() => {
  const l = letter.value
  if (!l) return ''
  const sub = l.subject != null ? String(l.subject).trim() : ''
  if (sub && sub.length <= SUMMARY_STRIP_SUBJECT_MAX_LEN) return sub
  const n = normalizedViolations.value.length
  if (n > 0) return n === 1 ? '1 violation' : `${n} violations`
  if (sub) return sub.length <= 80 ? sub : '' // optional: show longer subject only if ≤80, else leave blank to avoid truncation
  return ''
})

// Gold/tracking store relative path (e.g. /inspections-compliance-enforcement-and-criminal-investigations/...). Build full FDA URL for the Source link.
const FDA_BASE_URL = 'https://www.fda.gov'
const sourceLetterUrl = computed(() => {
  const raw = letter.value?.warning_letter_url
  if (!raw || typeof raw !== 'string') return ''
  const s = raw.trim()
  if (!s) return ''
  if (s.toLowerCase().startsWith('http://') || s.toLowerCase().startsWith('https://')) return s
  const path = s.startsWith('/') ? s : `/${s}`
  return `${FDA_BASE_URL}${path}`
})

function showToast(message) {
  toastMessage.value = message
  setTimeout(() => { toastMessage.value = '' }, 2500)
}

async function copyBrief() {
  const l = letter.value
  if (!l?.executive_summary) {
    showToast('No executive summary available.')
    return
  }
  copyingBrief.value = true
  try {
    await navigator.clipboard.writeText(l.executive_summary)
    showToast('Brief copied.')
  } catch {
    showToast('Failed to copy brief.')
  } finally {
    copyingBrief.value = false
  }
}

const coreFactsKeys = [
  'company_name', 'letter_date', 'response_deadline', 'basis_for_violation',
  'facility_address', 'inspection_start_date', 'inspection_end_date'
]

const hasCoreFacts = computed(() => {
  if (!letter.value) return false
  return coreFactsKeys.some(k => letter.value[k] != null && String(letter.value[k]).trim() !== '')
})

const coreFactsDisplay = computed(() => {
  if (!letter.value) return {}
  const out = {}
  for (const k of coreFactsKeys) {
    const v = letter.value[k]
    if (v != null && String(v).trim() !== '') out[k] = v
  }
  return out
})

const hasCitations = computed(() => {
  if (!letter.value) return false
  const c = letter.value.cfr_citations
  const f = letter.value.fdc_act_sections
  const hasCfr = Array.isArray(c) ? c.length > 0 : !!c
  const hasFdc = Array.isArray(f) ? f.length > 0 : (typeof f === 'string' && f.trim() !== '')
  return hasCfr || hasFdc
})

const uniqueCfrCitations = computed(() => {
  const c = letter.value?.cfr_citations
  if (!Array.isArray(c)) return []
  return [...new Set(c)]
})

const uniqueFdcActSections = computed(() => {
  const f = letter.value?.fdc_act_sections
  if (Array.isArray(f)) return [...new Set(f)]
  if (typeof f === 'string' && f.trim()) {
    const parts = f.split(/[|,;]+/).map(s => s.trim()).filter(Boolean)
    return [...new Set(parts)]
  }
  return []
})

const hasProductsContent = computed(() => {
  const l = letter.value
  if (!l) return false
  return arrayHasItems(l.product_names_normalized) ||
         arrayHasItems(l.product_types) ||
         arrayHasItems(l.product_names) ||
         arrayHasItems(l.pharm_classes) ||
         arrayHasItems(l.product_ids)
})

function formatProductName(name) {
  if (!name) return ''
  const s = String(name).trim()
  if (s.toLowerCase() === '(b)(4)') {
    return 'FDA Redacted (b)(4) - Trade Secret'
  }
  if (s.toLowerCase().includes('(b)(4)')) {
    return s.replace(/\(b\)\(4\)/gi, '(b)(4) [FDA Redacted]')
  }
  return s
}

function formatCfrCitation(c) {
  if (!c || typeof c !== 'string') return c
  const s = c.trim()
  if (/^\d/.test(s)) return `21 CFR § ${s}`
  if (/^21\s*CFR/i.test(s)) return s
  return `21 CFR § ${s}`
}

const hasCaseDetailsSidebar = computed(() => {
  if (!letter.value) return false
  const l = letter.value
  return arrayHasItems(l.prior_violation_references) ||
    arrayHasItems(l.prior_warning_letter_dates) ||
    arrayHasItems(l.cited_guidance_documents) ||
    arrayHasItems(l.technical_failure_details) ||
    arrayHasItems(l.contamination_types) ||
    arrayHasItems(l.oos_oot_results) ||
    arrayHasItems(l.enforcement_escalation_indicators) ||
    arrayHasItems(l.form_483_history)
})

function sanitizeViolationText(text) {
  if (text == null) return ''
  return String(text)
    .replace(/\\n/g, '\n')
    .replace(/\s+/g, ' ')
    .trim()
}

function violationTextFromObject(obj) {
  if (!obj || typeof obj !== 'object') return ''
  const keys = [
    'violation_finding',
    'Violation Finding',
    'description',
    'finding',
    'violation'
  ]
  for (const k of keys) {
    const v = obj[k]
    if (v != null && String(v).trim() !== '') return sanitizeViolationText(v)
  }
  return ''
}

function parseViolationPayload(raw) {
  if (typeof raw !== 'string') return []
  const s = raw.trim()
  if (!s) return []

  // Case 1: JSON array string
  if (s.startsWith('[') && s.endsWith(']')) {
    try {
      const arr = JSON.parse(s)
      if (Array.isArray(arr)) {
        return arr
          .map((x) => (typeof x === 'string' ? sanitizeViolationText(x) : violationTextFromObject(x)))
          .filter(Boolean)
      }
    } catch (_) {}
  }

  // Case 2: One or more JSON objects joined by "|"
  const looksLikeJsonObjects = s.startsWith('{') || s.includes('|{')
  if (looksLikeJsonObjects) {
    const parts = s.split('|').map((p) => p.trim()).filter(Boolean)
    const parsed = []
    for (const p of parts) {
      if (!(p.startsWith('{') && p.endsWith('}'))) continue
      try {
        const obj = JSON.parse(p)
        const text = violationTextFromObject(obj)
        if (text) parsed.push(text)
      } catch (_) {}
    }
    if (parsed.length) return parsed
  }

  // Case 3: plain string
  return [sanitizeViolationText(s)]
}

const normalizedViolations = computed(() => {
  const list = letter.value?.violations
  if (!Array.isArray(list) || list.length === 0) return []

  const out = []
  const seen = new Set()

  for (const item of list) {
    if (!item || typeof item !== 'object') continue
    const base = { ...item }
    const raw = item.violations

    let extracted = []
    // Gold consolidation now writes canonical violation_finding (plain text)
    if (item.violation_finding && String(item.violation_finding).trim()) {
      extracted = [sanitizeViolationText(item.violation_finding)]
    } else if (typeof raw === 'string') {
      extracted = parseViolationPayload(raw)
    } else if (Array.isArray(raw)) {
      extracted = raw.map((x) => sanitizeViolationText(x)).filter(Boolean)
    } else if (raw && typeof raw === 'object') {
      const t = violationTextFromObject(raw)
      if (t) extracted = [t]
    }

    if (!extracted.length) {
      const fallback = sanitizeViolationText(raw)
      if (fallback) extracted = [fallback]
    }

    for (const text of extracted) {
      const normalizedKey = text.toLowerCase().replace(/\s+/g, ' ').trim()
      if (!normalizedKey || seen.has(normalizedKey)) continue
      seen.add(normalizedKey)
      out.push({ ...base, violations: text })
    }
  }

  return out
})

/** Violation headings that are guaranteed unique (duplicates get " (2)", " (3)", etc.). */
const violationTitles = computed(() => {
  const list = normalizedViolations.value
  if (!list || !list.length) return []
  const raw = list.map((v, idx) => deriveViolationTitle(v, idx))
  const seen = new Map()
  return raw.map((title) => {
    const count = (seen.get(title) ?? 0) + 1
    seen.set(title, count)
    return count === 1 ? title : `${title} (${count})`
  })
})

function arrayHasItems(arr) {
  return Array.isArray(arr) && arr.length > 0
}

/**
 * Derive a descriptive title for a violation from its text. Uses first sentence or clause
 * so the full violation can be read in the body; no truncation so the heading doesn't cut off.
 */
function deriveViolationTitle(v, idx) {
  const text = v?.violations
  if (!text || typeof text !== 'string') return `Observation ${idx + 1}`
  let t = text.trim().replace(/^["']|["']$/g, '')
  // Prefer the main clause before a citation like " (21 CFR ...)"
  const citationMatch = t.match(/^([^.(]+?)\s*\(\s*(?:21\s+CFR|e\.g\.)/i)
  if (citationMatch) t = citationMatch[1].trim()
  else {
    // First sentence (full), or first 200 chars if no sentence break - no truncation with "…"
    const firstSentence = t.split(/[.]\s+/)[0]
    if (firstSentence) t = firstSentence.trim()
    else t = t.slice(0, 200).trim()
    if (t.length === 200 && text.length > 200) t = t.replace(/\s+\S*$/, '')
  }
  t = t.replace(/\.$/, '').trim()
  return t || `Observation ${idx + 1}`
}

function formatLabel(key) {
  return key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
}

function norm(s) {
  if (s == null || typeof s !== 'string') return ''
  return s.trim().replace(/\s+/g, ' ')
}

function normalizeForComparison(s) {
  if (s == null) return ''
  return String(s)
    .toLowerCase()
    .replace(/\b(fifteen)\s*\(\s*15\s*\)/g, '15')
    .replace(/[“”"']/g, '')
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function normalizeFieldValue(value) {
  if (value == null) return null
  const text = String(value).trim()
  if (!text) return null
  const list = toDisplayList(text)
  if (list.length > 1) {
    return list.map(normalizeForComparison).filter(Boolean).sort().join(' | ')
  }
  return normalizeForComparison(text)
}

function toDisplayList(value) {
  if (value == null) return []
  const text = String(value).trim()
  if (!text) return []
  if (!text.includes('|')) return [text]
  return text.split('|').map((x) => x.trim()).filter(Boolean)
}

/** True when we should hide the FDA observation block (same as or redundant with title). */
function observationRedundant(observationText, title) {
  const o = norm(observationText)
  const t = norm(title)
  if (!o || !t) return false
  if (o === t) return true
  if (o.startsWith(t)) {
    const rest = o.slice(t.length).trim()
    if (!rest || rest === '.' || rest.length < 30) return true
  }
  return false
}

/** When observation is title + more, return only the extra part for display; else return full observation. */
function observationExtraOnly(observationText, title) {
  const o = norm(observationText)
  const t = norm(title)
  if (!o || !t || !o.startsWith(t)) return observationText
  const rest = o.slice(t.length).trim()
  if (!rest || rest === '.') return null
  return rest
}

const actionFieldMeta = [
  { key: 'required_actions', label: 'Required Action' },
  { key: 'potential_enforcement_actions', label: 'Potential Enforcement Actions' },
  { key: 'company_response_summary', label: 'Company Response Summary' },
  { key: 'fda_assessment_of_response', label: 'FDA Assessment of Response' },
  { key: 'response_gaps_identified', label: 'Response Gaps Identified' },
  { key: 'outstanding_issues', label: 'Outstanding Issues' },
  { key: 'current_remediation_status', label: 'Remediation Status' }
]

const consolidatedActionFields = computed(() => {
  const list = normalizedViolations.value
  if (!list || !list.length) return []

  return actionFieldMeta
    .map(({ key, label }) => {
      const uniqueByNormalized = new Map()
      for (const v of list) {
        const values = toDisplayList(v[key])
        for (const raw of values) {
          const normalized = normalizeFieldValue(raw)
          if (!normalized) continue
          if (!uniqueByNormalized.has(normalized)) uniqueByNormalized.set(normalized, raw)
        }
      }
      return { key, label, items: Array.from(uniqueByNormalized.values()) }
    })
    .filter((field) => field.items.length > 0)
})

const hasActionsContent = computed(() => consolidatedActionFields.value.length > 0)

async function load() {
  const id = route.params.id
  if (!id) {
    error.value = 'Missing letter id'
    loading.value = false
    return
  }
  loading.value = true
  error.value = null
  letter.value = null
  try {
    letter.value = await fetchLetterDetail(id)
  } catch (e) {
    error.value = e.message || 'Failed to load letter'
  } finally {
    loading.value = false
  }
}

watch(() => route.params.id, load, { immediate: true })
</script>
