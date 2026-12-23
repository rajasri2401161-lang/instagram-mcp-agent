import react from '@vitejs/plugin-react'
import tw from '@tailwindcss/vite'
export default { plugins: [react(), tw()], server: { proxy: { '/api': 'http://localhost:8000' } } }
