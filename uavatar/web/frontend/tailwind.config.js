// Design tokens taken from the UAvatar references (docs_web/SCREEN_MAPPING_UI.md).
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: { sans: ['Poppins', 'system-ui', 'sans-serif'] },
      colors: {
        ink: { 950: '#070b18', 900: '#0b1124', 850: '#0e1630', 800: '#131c38', 700: '#1c2747', 600: '#2a3658' },
        line: '#232e4d',
        muted: '#8b94ad',
        accent: { DEFAULT: '#7c5cff', soft: '#2b2260', blue: '#3b82f6', cyan: '#22c3ee', green: '#22c58b', red: '#e5484d' },
      },
      backgroundImage: {
        'cta': 'linear-gradient(90deg,#7c5cff 0%,#3b82f6 60%,#22c3ee 100%)',
        'sidebar': 'linear-gradient(180deg,#0e1630 0%,#0d1a3e 70%,#10245a 100%)',
      },
      boxShadow: { glow: '0 0 0 1px #7c5cff, 0 8px 30px -10px rgba(124,92,255,.55)' },
    },
  },
  plugins: [],
}
