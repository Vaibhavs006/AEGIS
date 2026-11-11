/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#0a0c0f", 900: "#0f1216", 850: "#14181d", 800: "#191e25", 700: "#232a33", 600: "#313a46" },
        fg: { DEFAULT: "#e4e8ee", muted: "#9aa4b2", faint: "#6b7584" },
        accent: { DEFAULT: "#5b9cf5", soft: "#1b2a42", strong: "#8bbaf9" },
        ok: "#4cb782",
        warn: "#d9a441",
        bad: "#e0635d",
        violet: "#a48cf0",
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      fontSize: { "2xs": ["0.6875rem", "1rem"] },
    },
  },
  plugins: [],
};
