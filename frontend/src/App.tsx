import { AppShell } from '@astryxdesign/core/AppShell'
import { Banner } from '@astryxdesign/core/Banner'
import { Layout, LayoutContent } from '@astryxdesign/core/Layout'
import { SideNav, SideNavHeading, SideNavItem, SideNavSection } from '@astryxdesign/core/SideNav'
import { Spinner } from '@astryxdesign/core/Spinner'
import { useEffect, useState, type ReactNode } from 'react'
import { api, call, useAction, useOnMount, type Info } from './api'
import { Account } from './pages/Account'
import { Buy } from './pages/Buy'
import { Home } from './pages/Home'
import { Orders } from './pages/Orders'
import { Rebalance } from './pages/Rebalance'
import { Reservations } from './pages/Reservations'
import { Sell } from './pages/Sell'
import { Targets } from './pages/Targets'

const PAGES: { id: string; label: string; render: (info: Info) => ReactNode }[] = [
  { id: 'home', label: '현황', render: () => <Home /> },
  { id: 'account', label: '잔고', render: () => <Account /> },
  { id: 'buy', label: '매수', render: () => <Buy /> },
  { id: 'sell', label: '매도', render: () => <Sell /> },
  { id: 'targets', label: '목표 비중', render: () => <Targets /> },
  { id: 'rebalance', label: '리밸런싱', render: info => <Rebalance info={info} /> },
  { id: 'reservations', label: '예약 거래', render: info => <Reservations info={info} /> },
  { id: 'orders', label: '주문과 체결', render: () => <Orders /> },
]

const pageFromHash = () => PAGES.find(p => `#${p.id}` === window.location.hash) ?? PAGES[0]

export default function App() {
  const { error, run } = useAction()
  const [info, setInfo] = useState<Info | null>(null)
  const [page, setPage] = useState(pageFromHash)

  useOnMount(async () => {
    const reply = await run('info', () => call(api.GET('/api/info')))
    if (reply) setInfo(reply)
  })

  useEffect(() => {
    const follow = () => setPage(pageFromHash())
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])

  const banner = error ? (
    <Banner status="error" title={error} />
  ) : (
    info && (
      <Banner status={info.mode === 'paper' ? 'info' : 'error'} title={`현재 모드: ${info.mode_label}`} />
    )
  )

  return (
    <AppShell
      banner={banner}
      sideNav={
        <SideNav header={<SideNavHeading heading="Buycycle" />}>
          <SideNavSection title="메뉴" isHeaderHidden>
            {PAGES.map(p => (
              <SideNavItem key={p.id} label={p.label} href={`#${p.id}`} isSelected={p.id === page.id} />
            ))}
          </SideNavSection>
        </SideNav>
      }
    >
      <Layout
        height="fill"
        content={<LayoutContent padding={6}>{info ? page.render(info) : !error && <Spinner />}</LayoutContent>}
      />
    </AppShell>
  )
}
