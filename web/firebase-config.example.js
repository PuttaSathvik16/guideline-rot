/**
 * Copy to firebase-config.js and fill in values from Firebase Console:
 * Project settings → General → Your apps → Web app config.
 *
 * firebase-config.js is gitignored - safe to keep locally, never commit secrets
 * you do not intend to publish (service account JSON stays out of the browser).
 */
export const firebaseConfig = {
  apiKey: "YOUR_API_KEY",
  authDomain: "YOUR_PROJECT.firebaseapp.com",
  projectId: "YOUR_PROJECT_ID",
  storageBucket: "YOUR_PROJECT.appspot.com",
  messagingSenderId: "000000000000",
  appId: "1:000000000000:web:abcdef",
};

/** Set true to load web/data/trust_scores.json locally without Firestore. */
export const useLocalDemo = false;

/**
 * ⚠️  BROWSER-EXPOSED GEMINI KEY - REFERRER RESTRICTION REQUIRED BEFORE DEPLOY
 *
 * This key is shipped in client-side JavaScript and can be extracted from the
 * page source. It MUST NOT be the same key used by the GitHub Actions pipeline.
 *
 * Before deploying to Firebase Hosting:
 * 1. Create a separate API key in Google AI Studio.
 * 2. Under key restrictions, limit it to HTTP referrers for your Hosting domain
 *    only (e.g. https://your-project.web.app/* and https://your-project.firebaseapp.com/*).
 * 3. Set daily quota low enough for demo traffic.
 *
 * Referrer restriction limits abuse to your deployed origin; it does not make the
 * key secret. Never use an unrestricted key here.
 */
export const geminiQaConfig = {
  apiKey: "YOUR_REFERRER_RESTRICTED_DEMO_KEY",
  model: "gemini-2.5-flash",
};
