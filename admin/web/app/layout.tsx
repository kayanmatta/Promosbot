import "./globals.css"

export const metadata = {
  title: "KW Promos · Administração",
  robots: {index: false, follow: false},
  icons: { icon: "/brand/favicon.png" },
}

export default function Layout({children}:{children:React.ReactNode}) {
  return <html lang="pt-BR"><body>{children}</body></html>
}
