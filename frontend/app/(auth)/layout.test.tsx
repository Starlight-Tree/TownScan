import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import AuthLayout from './layout';

describe('(auth) の枠（ログインの画面）', () => {
  it('サイドパネルも上の帯も出さず、テーマの切り替えも置かない。中身は main#main に入る', () => {
    const { container } = render(
      <AuthLayout>
        <p>ログインの中身</p>
      </AuthLayout>,
    );
    expect(container.querySelector('.app-sidebar')).toBeNull();
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
    expect(screen.queryByRole('banner')).not.toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'テーマ' })).not.toBeInTheDocument();
    // 戻るリンクはページが出す。枠は、行き先を持たない
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main');
    expect(within(screen.getByRole('main')).getByText('ログインの中身')).toBeInTheDocument();
  });
});
