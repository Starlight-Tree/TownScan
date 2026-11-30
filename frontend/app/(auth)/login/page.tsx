import Link from 'next/link';
import { redirect } from 'next/navigation';
import { googleLoginAction } from '../../../actions/auth';
import { BrandIcon } from '../../../components/icons';
import { getAuth } from '../../../lib/auth';
import { loginErrorMessage } from '../../../lib/login-error';
import { currentUser } from '../../../lib/session';

export const dynamic = 'force-dynamic';

// ログインは Google アカウントだけ（JobNavi・DocuNavi と同じ。はじめての方は、ログインすると、そのまま登録される）。
// 画面は、中央のカードに、アプリの絵と名前・ログインでできること 1 行・Google のボタンだけを置き（「ログイン」の言葉はボタンだけ）、カードの下に戻るリンクを出す。
// ログインは任意で、しなくても、チャット・地図・精度は、そのまま使える（ログインが要るのは、会話の履歴の保存だけ）。タブ名は、ほかのページと同じ TownScan のまま（このページも metadata を持たない）。
// 設定が足りないとき（Google の OAuth クライアントをまだ作っていない、など）は、「まだ設定されていません」と出して、ボタンは出さない（JobNavi は、ボタンを出して、押したあとにこの文へ戻す）。
// そのときは、1 行も「ログインは、いまは使えません」にする。戻るリンクはいつも出るので、行き止まりにならない。
// サイドパネルのメニューは、設定が足りないとき、このページへの入口を出さない（app/(site)/layout.tsx）。
export default async function LoginPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  if (await currentUser()) redirect('/');
  const configured = getAuth() !== null;
  const message = loginErrorMessage(configured ? (await searchParams).error : 'not_configured');
  return (
    <>
      <div className="auth-box">
        <BrandIcon />
        <h1>TownScan</h1>
        <p className="auth-lead">{configured ? '会話の履歴を保存できます' : 'ログインは、いまは使えません'}</p>
        {message ? (
          <p className="inline-error login-alert" role="alert">
            {message}
          </p>
        ) : null}
        {/* サーバーアクションのフォーム。JavaScript の読み込み前でも押せる */}
        {configured ? (
          <form action={googleLoginAction}>
            <button type="submit" className="google-button">
              <span className="google-button__logo" aria-hidden="true" />
              Google でログイン
            </button>
          </form>
        ) : null}
      </div>
      <Link href="/" className="auth-back">
        ← チャットと地図に戻る
      </Link>
    </>
  );
}
