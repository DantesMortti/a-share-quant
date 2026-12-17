/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        terminal: {
          bg: "#0b0f17",
          panel: "#111827",
          card: "#161f30",
          border: "#223047",
          accent: "#3b82f6",
        },
        ashare: {
          up: "#ef4444",    // A股红涨
          down: "#22c55e",  // A股绿跌
        },
      },
    },
  },
  plugins: [],
};
