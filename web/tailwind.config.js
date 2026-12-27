/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#f5f3ff", 100: "#ede9ff", 200: "#dcd5ff", 300: "#c1b4ff",
          400: "#9985ff", 500: "#7357f6", 600: "#6442e8", 700: "#5432cc", 800: "#4426a5", 900: "#37237a",
        },
        zinc: {
          50: "#f8f9fb", 100: "#f0f1f5", 200: "#e2e4eb", 300: "#c9cdd9",
          400: "#6a7184", 500: "#62687c", 600: "#52596d", 700: "#3d4357",
          800: "#292e40", 900: "#191d2f", 950: "#101322",
        },
      },
      borderRadius: { lg: "7px", xl: "9px", "2xl": "13px" },
      fontFamily: {
        sans: [
          "Segoe UI",
          "PingFang SC",
          "Microsoft YaHei",
          "Noto Sans CJK SC",
          "sans-serif",
        ],
        mono: ["JetBrains Mono", "Fira Code", "SFMono-Regular", "Consolas", "DejaVu Sans Mono", "Microsoft YaHei", "monospace"],
      },
    },
  },
  plugins: [],
};
