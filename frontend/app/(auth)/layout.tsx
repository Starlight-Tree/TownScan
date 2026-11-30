import type { ReactNode } from 'react';

// ログインの画面は、サイドパネルも上の帯も出さず、画面の中央に置く（戻るリンクは、ページがカードの下に出す）。テーマの切り替えは置かない（OS の設定に従う。左下のメニューで選んで保存した値があれば、その値）
export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="app">
      <main id="main" className="app__main auth-main" tabIndex={-1}>
        {children}
      </main>
    </div>
  );
}
