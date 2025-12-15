import "./globals.css";
import Header from "@/components/Header";

export const metadata = {
  title: "YouTube Highlight Extractor",
  description: "AI-powered video highlight extraction",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <Header />
        {children}
      </body>
    </html>
  );
}