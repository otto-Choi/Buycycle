# 계획 알림과 예약 거래

계획 알림은 리밸런싱 계획(종목별 매수·매도 수량, 지금·주문 뒤·목표 비중)을 주문 없이 알림으로 보낸다. 예약 거래는 리밸런싱 방식·금액·거래일을 저장해 두면 `buycycle run-reservations`가 전날 18시 뒤 실행에서 계획 알림을, 거래일 9시 뒤 실행에서 직전 알림을 보내고 10분(최소 9시 30분까지) 기다렸다가 다시 계산해 주문하고 결과를 알린다 (D-068).

## Sub-features
- `plan-alert-screen`: `리밸런싱` 메뉴의 `계획 알림 보내기` 버튼. `계획 알림을 보냈습니다.`가 뜬다.
- `plan-alert-cli`: `buycycle plan --amount N`이 매수만 계획을 출력하고 알림을 보낸다.
- `reserve`: `예약 거래` 메뉴의 `예약` 버튼(거래일 칸을 비우면 다음 영업일), `buycycle reserve --mode M [--amount N] [--date YYYY-MM-DD]`. 거래일 기본값은 다음 영업일이고, 오늘과 그 이전(`거래일은 내일 이후 영업일이어야 합니다`)이나 휴장일(`<날짜>는 영업일이 아닙니다`)은 거부한다.
- `reservations-list`: `예약 거래` 표(번호, 구분, 거래일, 방식, 금액, 상태, 메모, 취소·확인 버튼), `buycycle reservations`.
- `reservation-cancel`: 대기 중 예약마다 `예약 N번 취소` 버튼, `buycycle cancel-reservation N`. 끝난 예약은 `상태라 취소할 수 없습니다`.
- `telegram-cancel`: 봇에게 `/cancel N`을 보내면 `run-reservations`가 시작할 때나 직전 알림 뒤 대기 중(15초마다) 읽어 예약을 취소하고 `텔레그램 /cancel: 예약 N번: …, 취소됨`을 답한다(출력 줄과 알림). 번호가 없으면 `멈출 예약 번호를 붙여 보내 주세요 (예: /cancel 1)`, 끝난 예약은 `상태라 취소할 수 없습니다`. 다른 `/`로 시작하는 글(오타 `/cancle`, `/start` 등)에는 `텔레그램 /cancle: 모르는 명령입니다. 쓸 수 있는 명령은 /cancel 예약번호 (예약 거래 멈춤), /buy 금액 (다음 영업일 매수만 예약)`으로 답하고, `/`로 시작하지 않는 글은 무시한다. `TELEGRAM_CHAT_ID` 대화의 메시지만 받는다. 직전 알림에 `멈추려면 텔레그램 /cancel N, buycycle cancel-reservation N 또는 화면의 예약 취소`가 있다.
- `telegram-buy`: 봇에게 `/buy 금액`(`/buy@봇이름 금액`, 쉼표 허용 `/buy 1,000,000`)을 보내면 `run-reservations`가 `telegram-cancel`과 같은 때 읽어 다음 영업일 매수만 예약을 만들고 `텔레그램 /buy: 예약 N번: <거래일> 매수만 <금액>원, 예약됨. 전날 18시 뒤 실행에서 계획 알림, 거래일 오전에 직전 알림 뒤 10분 기다렸다가 주문합니다. 멈추려면 /cancel N`을 답한다(D-084). 금액이 없거나 양의 정수가 아니면(`/buy`, `/buy 0`, `/buy 십만`) `텔레그램 /buy: 매수 금액(원)을 붙여 보내 주세요 (예: /buy 1000000)`. 18시 뒤 실행이 처리하면 같은 실행에서 계획 알림도 나간다.
- `suggest-both`: 매수만 계획 알림(정기·임의 예약, `plan`, 화면 `계획 알림 보내기`)은 이번 매수 뒤에도 비중이 목표와 5%p 이상 다른 종목이 있으면 `⚖️ 목표 비중과 5.0%p 이상 차이: <종목 ±n.n%p, …>. 매수+매도 리밸런싱을 고려해 주세요 (리밸런싱 화면의 매수+매도 또는 buycycle rebalance --mode both)` 줄을 `⏸ 연속 미매수` 줄 앞에 붙인다(D-082). 이번 매수로 5%p 안에 드는 차이, 주식이 하나도 없던 계좌, 매도만·매수+매도 계획에는 붙지 않는다.
- `run-reservations`: 18시 뒤면 다음 영업일 예약의 계획 알림, 영업일 9시∼14시 50분이면 오늘까지의 예약을 주문. 할 일이 없으면 `할 일이 없습니다.`. 아침 실행에서 계획 알림을 아직 안 보낸 예약은 먼저 `오늘 예약 거래 계획` 알림을 보낸다. 직전 알림이 실패하면 `예약 N번: 직전 알림 실패로 주문하지 않음, 다음 실행에서 다시. …`, 이미 취소되었거나 다른 실행이 맡은 예약은 `예약 N번: 취소되었거나 다른 실행이 맡아 주문하지 않음`.
- `monthly`: `MONTHLY_AMOUNT`가 0보다 크면 그 달 첫 `run-reservations` 실행이 그 달 정기 예약을 하나 만든다(거래일은 그 달 첫 영업일과 다음 주문 가능 영업일 중 늦은 날. 그날이 다음 달이면 만들지 않는다)(`정기 매수 예약` 줄, 목록에 `(정기)`, 화면 표 `구분` 열). 취소한 달은 다시 만들지 않고 그 달 금액을 이월한다. 정기 예약의 계획 알림 끝에는 이번 계획에서도 사지 않는 종목이 지난 정기 매수부터 2번 이상 이어서 빠졌으면 `⏸ 연속 미매수: <종목> N번째`가 붙는다. 같은 날 임의 예약이 있으면 정기 예약을 먼저 주문한다. 이월액이 있으면 계획·직전 알림 제목에 `월 X원 + 이월 Y원`이 붙고, 실행이 끝나면 체결 결과 알림에 `다음 정기 매수로 이월: N원`이 나온다. 체결 확인이 중간에 멈추거나 취소가 확인되지 않은 주문이 남으면 이월하지 않고 `체결을 알 수 없어 이월은 기록하지 않았습니다`가 나온다. 이월액은 `현황`(`#home`)의 `정기 매수와 예약` 카드에 `월 금액`, `이번 달 정기 매수`, `다음 예약`과 함께 보인다. 명령으로 보는 방법은 없다.
- `missed`: 그날 주문할 수 없는 시각(영업일 주문 시간이 지났거나 휴장일)에 실행했는데 거래일이 지난 대기 예약이 있으면 다음 영업일로 옮기고 `예약 N번: <거래일>에 주문하지 못해 <다음 영업일>에 다시 합니다` 줄과 `⚠️ 정기 예약 N번 …` 알림을 낸다(예약됨으로 돌아가 18시 뒤면 계획 알림도 다시). 정기 예약의 다음 영업일이 다음 달이면 `그 달 안에 남은 거래일이 없어 멈춤`으로 실패하고 그 달 금액을 이월한다(`다음 정기 매수로 이월: N원`). 그날 아직 주문할 수 있으면 옮기지 않고 직전 알림에 `(예정일 <날짜>, 늦게 실행)`을 붙여 주문한다.
- `settle`: 예약 주문 뒤 체결을 30초마다 확인하고, 5분 안에 다 체결되지 않으면 미체결을 취소하고 재주문(최대 2번), 끝나면 `체결 결과` 알림. `주문 없음 확인`이 된 주문도 재주문한다.
- `failure`: 주문 전 실패는 메모에 원인을 남긴다. 현금 부족이면 `이체 확인: `으로 시작하고, 정기 예약은 `주문 전 실패, <날짜>에 다시 합니다`로 같은 달 다음 영업일에 다시 한다. `run-reservations` 자체가 실패하면 stderr `오류: …`, `buycycle.log`, `예약 실행(run-reservations)이 멈췄습니다` 알림이 남는다.
- `stale-ordering`: `주문 중`으로 2시간 넘게 남은 예약은 실행이 끊긴 것으로 보고 다음 `run-reservations`가 시작할 때 `주문 중에 실행이 끊겼습니다`로 닫는다. 주문이 하나도 없던 정기 예약은 `주문 전 실패, <날짜>에 다시 합니다: 주문 중에 실행이 끊겼습니다`로 같은 달 다음 영업일에 다시 하고, 그 밖에는 `실패 주문 단계에서 멈춤: 주문 중에 실행이 끊겼습니다`(주문이 나간 정기 예약은 `. 체결을 알 수 없어 이월은 기록하지 않았습니다`가 붙는다).
- `resolve`: 주문이 나간 뒤 실패한 예약은 확인할 때까지 멈춘다. 실패 알림에 `확인: buycycle resolve-reservation N --carry(남은 금액 이월) 또는 --rebuy(못 산 금액 다시 매수), 또는 화면 예약 거래의 확인 버튼`이 붙고, `buycycle reservations`는 그 예약 아래에 같은 줄을 출력한다. 화면은 표 위에 `주문이 나간 뒤 실패한 예약이 있습니다` 배너와 그 예약 행에 `예약 N번 남은 금액 이월`(임의 예약은 `예약 N번 그대로 끝냄`), `예약 N번 못 산 금액 다시 매수`(매수만 예약만) 버튼을 보인다. 확인하면 그 예약의 주문(재주문 포함) 체결을 다시 조회한 뒤 `일부 완료`로 끝내고 메모를 `확인: 매수 체결 X원, <고른 것>. … 실패 때: <원래 메모>`로 바꾼다.
  - 이월(`--carry`): 정기 예약이면 `월 금액 − 매수 체결 금액`을 이월 장부에 넣고 `예약 N번 확인 (남은 금액 이월)` 알림에 `다음 정기 매수로 이월: N원`이 나온다. 임의 예약은 이월하지 않고 끝낸다.
  - 다시 매수(`--rebuy`): `예약 금액 − 매수 체결 금액`으로 다음 영업일 임의 매수만 예약을 새로 만들고(`못 산 X원은 <날짜>에 다시 매수`, 알림 `예약 M번: <날짜> 매수만 X원 예약`), 실패한 달은 이월하지 않는다. 남은 금액이 없으면 `못 산 금액이 없습니다`로 거부한다.
  - 아직 끝나지 않은 주문이 있으면 메모와 알림에 `체결이 끝나지 않은 주문: 주문 N번, 증권사 앱에서 확인해 주세요`가 붙는다.
  - 실패가 아니거나 주문이 없던 예약, 이미 확인한 예약은 `확인할 것이 없습니다`로 거부한다(명령 exit 1, 화면 오류 배너).

## How to get to it (user POV)
- 화면 왼쪽 메뉴 `리밸런싱`(`#rebalance`)의 `계획 알림 보내기`, `예약 거래`(`#reservations`).
- 터미널에서 `uv run buycycle plan --amount 1500000`, `uv run buycycle reserve --mode buy --amount 1500000`, `uv run buycycle reservations`, `uv run buycycle cancel-reservation 1`, `uv run buycycle resolve-reservation 1 --carry`, `uv run buycycle run-reservations`.
- 실제 운영에서는 OS 스케줄러가 `run-reservations`를 20시와 영업일 9시 20분에 실행한다.

## Driving it with verify.py and the built-in browser
전제:
- `verify.py doctor`가 모두 `OK`.
- 목표 비중은 `launch --targets`의 CSV(없으면 `config/targets.csv`)를 처음 한 번 가져온 값이다. 실행 중에 바꾸려면 [목표 비중](./targets.md)을 본다.
- 알림은 `.cache/verify-buycycle/runs/<실행ID>/notifications.log`에 쌓인다.

- **화면 계획 알림.** `리밸런싱` 폼에서 `매수만`, 금액 1500000을 넣고 `계획 알림 보내기`를 누른다. `계획 알림을 보냈습니다.`가 뜨고 `notifications.log`에 `계획 (매수만`과 종목 줄이 있다.
- **명령 계획 알림.** `verify.py cli -- plan --amount 1500000`. exit 0, stdout에 `알림을 보냈습니다.`, 로그에 `매수 계획`이 하나 더 있다.
- **예약.** `예약 거래` 폼에서 `매수만`, 금액 1500000, 거래일은 비우고 `예약`을 누른다. `예약 1번: <다음 영업일> 매수만 1,500,000원, 예약됨`과 예상 계획이 뜬다. `verify.py cli -- reservations`도 같은 줄을 출력한다. 명령 `reserve`는 예상 계획(`지금 시세로 계산한 예상 (매수만)`) 뒤에 `…, 예약됨. 전날 18시 뒤 실행에서 계획 알림, 거래일 오전 주문`을 출력한다.
- **취소.** `예약 1번 취소`를 누른다. `verify.py cli -- reservations`에 `취소됨`이 나오고, `verify.py cli -- cancel-reservation 1`은 exit 1, stderr에 `상태라 취소할 수 없습니다`.
- **정기 예약.** `verify.py cli -- run-reservations`를 실행하면 시각과 관계없이 `예약 N번: YYYY-MM 정기 매수 예약 (<거래일>, <금액>원)` 줄이 나온다. 거래일 전날 18시 뒤면 `계획 알림 보냄`도 나온다. 18시 뒤에는 다음 달 정기 예약도 만들 수 있다. `verify.py cli -- reservations`에 `(정기)`가 붙는다. 한 번 더 실행해도 정기 예약은 늘지 않는다. 정기 예약을 `verify.py cli -- cancel-reservation N`으로 취소하고 `#home`을 열면 `이월액`이 그 금액이다. 검증 실행은 `MONTHLY_AMOUNT`를 사용자 설정에서 그대로 받으므로, 0이면 이 줄이 없다.
- **매수+매도 제안.** `verify.py launch --targets config/targets.example.csv --holdings 069500=1000`으로 띄우고 `verify.py cli -- plan --amount 1500000`을 실행하면 `notifications.log`의 계획 끝에 `⚖️ 목표 비중과 5.0%p 이상 차이: 069500 +26.9%p, 360750 -27.0%p. …`가 있다. 보유 없이 띄우면(`--holdings` 없음) 이 줄이 없다.
- **실행기.** 새 예약을 만들고 `verify.py cli -- run-reservations`를 실행한다. 18시 뒤면 `계획 알림 보냄`과 로그의 `내일 예약 거래 계획`이 나온다. 정기 예약이 이미 있고 18시 전이면 `할 일이 없습니다.`가 정상이다.

- **확인 거부.** 취소한 예약에 `verify.py cli -- resolve-reservation 1 --carry`를 실행하면 exit 1, stderr에 `확인할 것이 없습니다`. 표에 확인 버튼과 `주문이 나간 뒤 실패한 예약이 있습니다` 배너가 없다.

## Gotchas
- 주문 뒤 실패(`resolve`)와 `stale-ordering`은 실행이 주문 중에 끊겨야 생겨 화면과 명령만으로는 만들 수 없다. 검증 실행의 DB(`.cache/verify-buycycle/runs/<실행ID>/buycycle.db`)에 `ReservationRepository.create(status="ordering", now=<2시간보다 전>)`와 그 예약의 요청 키(`reservation-<번호>:buy:069500`)로 `OrderRepository.create(status="ordering")`를 넣고 `verify.py cli -- run-reservations`를 돌리면 `실패`가 되어 배너와 확인 버튼이 보인다(2026-12-05 확인). fake에는 그 주문이 없어 확인 때 `주문 없음 확인`으로 바뀌고 매수 체결은 0원이다. 체결된 몫의 이월과 재주문까지 본 다시 매수는 `tests/test_reservations.py`가 증명한다.
- 오전 주문 경로는 직전 알림 뒤 실제로 10분을 기다리므로 `cli`가 그동안 끝나지 않는다. 대기, 취소, 따라잡기, 놓친 예약 옮김·말일 실패, 늦은 시각 거부는 `tests/test_reservations.py`가 시계를 바꿔 증명한다. 실제 경로는 거래일 오전에 kis로 한 번 돌려 본다.
- 자동 체결 확인과 재주문은 fake에서 늘 전량 체결되어 보이지 않는다. 미체결·재주문 경로는 `tests/test_reservations.py`가 증명하고, 실제 경로는 kis 장중 실행에서 본다.
- 계획 알림 시각은 실행 시각에 달렸다. 18시 전에 `run-reservations`를 돌리면 계획 알림이 나가지 않는다.
- 직전 알림이 실패하면 주문하지 않고 예약을 다음 실행으로 남긴다. 결과·체결 알림 실패는 주문을 막지 않는다 (D-067).
- `telegram-buy`도 같은 이유로 구동할 수 없다. 처리 규칙은 `tests/test_reservations.py::test_telegram_buy_reserves_a_buy_only_for_the_next_trading_day`가 증명하고, 실제 경로는 사용자의 봇에 `/buy 1000000`을 보낸 뒤 `uv run buycycle run-reservations`를 실행해 답과 `buycycle reservations`를 본다.
- `telegram-cancel`은 검증 실행(`NOTIFIER=file`)에서 수신을 하지 않아 이 하네스로 구동할 수 없다. 처리 규칙은 `tests/test_reservations.py`(대기 중 취소, 아침 실행 전 취소)와 `tests/test_order_alerts.py`(내 chat id만, offset 확인)가 증명한다. 실제 경로는 사용자의 봇으로 예약을 하나 만들고 `/cancel N`을 보낸 뒤 `uv run buycycle run-reservations`를 실행해 본다.
- 휴장일은 `holidays`의 KRX 달력과 `config/market-holidays.txt`(한 줄에 YYYY-MM-DD)로 판단한다.
