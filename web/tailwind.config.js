/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#edf4ff", 100: "#d9e8ff", 200: "#bfd7ff", 300: "#99bdfa",
          400: "#5487df", 500: "#2167d8", 600: "#155bc9", 700: "#154da4", 800: "#163f84", 900: "#173563",
        },
        zinc: {
          50: "#f6f8fc", 100: "#eef3f9", 200: "#dce4ef", 300: "#c1cede",
          400: "#5a6b82", 500: "#53637b", 600: "#44546c", 700: "#34455e",
          800: "#26374e", 900: "#17263e", 950: "#11213a",
        },
      },
      fontFamily: {
        sans: [
          "Segoe UI",
          "PingFang SC",
          "Microsoft YaHei",
          "Noto Sans CJK SC",
          "sans-serif",
        ],
        mono: ["JetBrains Mono", "Fira Code", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
