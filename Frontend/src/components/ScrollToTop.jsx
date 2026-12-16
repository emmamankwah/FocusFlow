import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

export default function ScrollToTop() {
  const { pathname, hash } = useLocation()

  useEffect(() => {
    if (hash) {
      const targetId = hash.replace(/^#/, '')
      if (targetId) {
        // Defer one frame so lazy-loaded target sections mount first.
        const raf = requestAnimationFrame(() => {
          const el = document.getElementById(targetId)
          if (el) {
            el.scrollIntoView({ behavior: 'smooth', block: 'start' })
          }
        })
        return () => cancelAnimationFrame(raf)
      }
    }

    // `instant` avoids the global smooth scrolling animating a route change.
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
    return undefined
  }, [pathname, hash])

  return null
}
