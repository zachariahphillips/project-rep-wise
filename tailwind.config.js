/** @type {import('tailwindcss').Config} */
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;

module.exports = {
  darkMode: "media",
  content: [
    "./templates/**/*.html",
    "./app.py",
  ],
  theme: {
    extend: {
      colors: {
        canvas: token("canvas"),
        surface: token("surface"),
        sunk: token("sunk"),
        ink: { DEFAULT: token("ink"), muted: token("ink-muted") },
        line: token("line"),
        edge: token("edge"),
        volt: { DEFAULT: token("volt"), ink: token("volt-ink") },
        charge: { DEFAULT: token("charge"), ink: token("charge-ink") },
        pr: { DEFAULT: token("pr"), ink: token("pr-ink") },
        success: { DEFAULT: token("success"), ink: token("success-ink") },
        danger: { DEFAULT: token("danger"), ink: token("danger-ink") },
        pattern: {
          push: token("pattern-push"),
          pull: token("pattern-pull"),
          legs: token("pattern-legs"),
          core: token("pattern-core"),
          arms: token("pattern-arms"),
          conditioning: token("pattern-conditioning"),
        },
      },
      fontFamily: {
        text: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["Archivo", "Inter", "ui-sans-serif", "system-ui", "sans-serif"],
      },
      fontSize: {
        "display-sm": ["1.75rem", { lineHeight: "1.1" }],
        display: ["2.5rem", { lineHeight: "1.05" }],
        "display-lg": ["3.5rem", { lineHeight: "1" }],
      },
      boxShadow: {
        sticker: "4px 4px 0 0 rgb(var(--sticker))",
        "sticker-sm": "2px 2px 0 0 rgb(var(--sticker))",
      },
    },
  },
  plugins: [],
};
