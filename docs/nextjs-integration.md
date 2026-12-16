# Next.js Integration Guide for PMML Chatbot Widget

This guide explains how to integrate the PMML Chatbot widget into Next.js applications (App Router and Pages Router).

---

## 1. Environment Configuration

Define the API base URL and asset host in your `.env.local` file:

```env
NEXT_PUBLIC_CHATBOT_ASSET_URL=https://chat.pmml.gov.in/assets
NEXT_PUBLIC_CHATBOT_API_URL=https://chat-api.pmml.gov.in
```

---

## 2. App Router Integration (`app/layout.tsx`)

In Next.js App Router, load the stylesheet in your root layout and embed the loader script using `next/script`:

```tsx
import Script from 'next/script';
import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'PMML Portal',
  description: 'Official Portal of Prime Ministers Museum & Library',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const assetUrl = process.env.NEXT_PUBLIC_CHATBOT_ASSET_URL || 'http://localhost:5173';
  const apiUrl = process.env.NEXT_PUBLIC_CHATBOT_API_URL || 'http://localhost:8000';

  return (
    <html lang="en">
      <head>
        {/* Load Widget Stylesheet */}
        <link rel="stylesheet" href={`${assetUrl}/pmml-chatbot.css`} />
      </head>
      <body>
        {children}

        {/* Load Widget Script safely with next/script */}
        <Script
          src={`${assetUrl}/pmml-chatbot.js`}
          strategy="lazyOnload"
          data-pmml-chatbot
          data-api-base-url={apiUrl}
          data-title="Ask PMML"
          data-language="en"
        />
      </body>
    </html>
  );
}
```

---

## 3. Pages Router Integration (`pages/_app.tsx` / `pages/_document.tsx`)

For applications using the Next.js Pages Router:

### Step 1: Add CSS to `pages/_document.tsx`

```tsx
import { Html, Head, Main, NextScript } from 'next/document';

export default function Document() {
  const assetUrl = process.env.NEXT_PUBLIC_CHATBOT_ASSET_URL || 'http://localhost:5173';

  return (
    <Html lang="en">
      <Head>
        <link rel="stylesheet" href={`${assetUrl}/pmml-chatbot.css`} />
      </Head>
      <body>
        <Main />
        <NextScript />
      </body>
    </Html>
  );
}
```

### Step 2: Add Script to `pages/_app.tsx`

```tsx
import type { AppProps } from 'next/app';
import Script from 'next/script';
import '../styles/globals.css';

export default function App({ Component, pageProps }: AppProps) {
  const assetUrl = process.env.NEXT_PUBLIC_CHATBOT_ASSET_URL || 'http://localhost:5173';
  const apiUrl = process.env.NEXT_PUBLIC_CHATBOT_API_URL || 'http://localhost:8000';

  return (
    <>
      <Component {...pageProps} />
      <Script
        src={`${assetUrl}/pmml-chatbot.js`}
        strategy="lazyOnload"
        data-pmml-chatbot
        data-api-base-url={apiUrl}
        data-title="Ask PMML"
        data-language="en"
      />
    </>
  );
}
```

---

## 4. Programmatic Client-Side Initialization

If you prefer programmatic initialization in a React component instead of data attributes:

```tsx
'use client';

import { useEffect } from 'react';
import Script from 'next/script';

declare global {
  interface Window {
    PMMLChatbot?: {
      init: (config: Record<string, any>) => Promise<any>;
    };
  }
}

export function ChatbotLoader() {
  const assetUrl = process.env.NEXT_PUBLIC_CHATBOT_ASSET_URL || 'http://localhost:5173';
  const apiUrl = process.env.NEXT_PUBLIC_CHATBOT_API_URL || 'http://localhost:8000';

  const handleScriptLoad = () => {
    if (window.PMMLChatbot) {
      window.PMMLChatbot.init({
        apiBaseUrl: apiUrl,
        title: 'Ask PMML',
        language: 'en',
      });
    }
  };

  return (
    <Script
      src={`${assetUrl}/pmml-chatbot.js`}
      strategy="lazyOnload"
      onLoad={handleScriptLoad}
    />
  );
}
```

---

## 5. Cleanup & Duplicate Initialization Considerations

1. **Idempotency**: The widget library internally enforces an initialization guard (`widgetInstance` check). Multiple calls to `PMMLChatbot.init()` will warn in console and return the existing instance without duplicating DOM elements.
2. **Fast Refresh / HMR**: During Next.js development, route changes do not re-inject duplicate launcher buttons because the element IDs and global singleton guard persist across soft navigation.
3. **Container Hydration**: Load the script with `strategy="lazyOnload"` or defer attribute to avoid blocking initial SSR hydration.

