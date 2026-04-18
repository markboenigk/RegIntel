<template>
  <div class="flex h-screen w-full overflow-hidden bg-background-light dark:bg-background-dark text-slate-900 dark:text-slate-100 font-display">
    <!-- Left Navigation Rail -->
    <aside class="w-64 bg-[#1A2B49] flex-shrink-0 flex flex-col h-full text-white z-20">
      <div class="h-16 flex items-center px-6 border-b border-white/10">
        <router-link to="/" class="flex items-center gap-3">
          <div class="h-8 w-8 rounded bg-gradient-to-br from-white/20 to-white/5 flex items-center justify-center">
            <span class="material-symbols-outlined text-white text-[20px]">security</span>
          </div>
          <h1 class="font-serif font-bold text-lg tracking-wide">RegIntel</h1>
        </router-link>
      </div>
      <nav class="flex-1 py-6 flex flex-col gap-1 overflow-y-auto">
        <router-link
          to="/app"
          class="sidebar-link flex items-center gap-3 px-6 py-3 text-sm font-medium transition-colors w-full"
          :class="$route.name === 'dashboard' || $route.name === 'letter-detail' ? 'text-white' : 'text-slate-300 hover:text-white'"
        >
          <span class="material-symbols-outlined" :class="{ 'fill-1': $route.name === 'dashboard' || $route.name === 'letter-detail' }">feed</span>
          Intelligence Feed
        </router-link>
        <router-link
          to="/analytics"
          class="sidebar-link flex items-center gap-3 px-6 py-3 text-sm font-medium transition-colors w-full"
          :class="$route.name === 'analytics' ? 'text-white' : 'text-slate-300 hover:text-white'"
        >
          <span class="material-symbols-outlined" :class="{ 'fill-1': $route.name === 'analytics' }">analytics</span>
          Analytics
        </router-link>
        <router-link
          to="/chat"
          class="sidebar-link flex items-center gap-3 px-6 py-3 text-sm font-medium transition-colors w-full"
          :class="$route.name === 'chat' ? 'text-white' : 'text-slate-300 hover:text-white'"
        >
          <span class="material-symbols-outlined" :class="{ 'fill-1': $route.name === 'chat' }">chat</span>
          Ask RegIna
        </router-link>
      </nav>
    </aside>

    <!-- Main content -->
    <main class="flex-1 flex flex-col h-full overflow-hidden relative min-w-0">
      <!-- Permanent white header bar: RegIntel, Intelligence Feed, Analytics -->
      <header class="h-14 flex-shrink-0 flex items-center gap-8 px-6 sm:px-8 bg-white dark:bg-[#1A2230] border-b border-slate-200 dark:border-slate-700">
        <router-link to="/" class="font-serif font-bold text-lg text-slate-900 dark:text-white tracking-wide hover:opacity-80 transition-opacity">RegIntel</router-link>
        <nav class="flex items-center gap-6">
          <router-link
            to="/app"
            class="text-sm font-medium transition-colors"
            :class="$route.name === 'dashboard' || $route.name === 'letter-detail' ? 'text-primary dark:text-white border-b-2 border-primary -mb-[1px] pb-3.5' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'"
          >
            Intelligence Feed
          </router-link>
          <router-link
            to="/analytics"
            class="text-sm font-medium transition-colors"
            :class="$route.name === 'analytics' ? 'text-primary dark:text-white border-b-2 border-primary -mb-[1px] pb-3.5' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'"
          >
            Analytics
          </router-link>
          <router-link
            to="/chat"
            class="text-sm font-medium transition-colors"
            :class="$route.name === 'chat' ? 'text-primary dark:text-white border-b-2 border-primary -mb-[1px] pb-3.5' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'"
          >
            Ask RegIna
          </router-link>
        </nav>
      </header>
      <div class="flex-1 min-h-0 overflow-hidden flex flex-col">
        <router-view />
      </div>
    </main>
  </div>
</template>

<script setup>
</script>
