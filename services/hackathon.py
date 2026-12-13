"""Current Hackathon service: Community-only Christmas/New Year Giftcard Networking Challenge."""

from __future__ import annotations

import secrets
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models.core import Community, HackathonParticipant, HackathonVote, User
from services.network import get_user_active_membership

HACKATHON_TITLE = "Christmas & New Year Giftcard Networking Hackathon"
HACKATHON_1_DEADLINE = "January 10, 2027"
HACKATHON_2_TITLE = "Crypto Edition — Build Network, Nominate Creators & Launch Crypto Projects"
HACKATHON_2_STATUS = "STARTING SOON"
HACKATHON_3_TITLE = "Hackathon 27 — Live Build & Launch Your Own Coin"
HACKATHON_3_STATUS = "COMING SOON"

HACKATHON_1_GUIDELINES_TEXT = (
    "📋 <b>Hackathon 1 — Official Guidelines</b>\n\n"
    "🛠 <b>1. What to Make (AI &amp; Vibe Coding Allowed!):</b>\n"
    "• Build a festive <b>Christmas &amp; New Year Greeting / Giftcard Website</b> (HTML/CSS/JS, React, or any stack).\n"
    "• <b>Vibe Coding &amp; AI Tools Allowed:</b> Use ChatGPT, Gemini, Claude, Cursor, Bolt, or v0 to design your site fast!\n"
    "• Host it free anywhere (GitHub Pages, Vercel, Netlify, etc.).\n\n"
    "🧩 <b>2. What Must Be on Your Website:</b>\n"
    "• Your <b>Unique Event ID</b> (e.g. <code>BL-EVT-1042</code>) displayed clearly.\n"
    "• A button/link to <code>https://t.me/DecentralisedCommunity_Bot?start=hakathon1</code>.\n\n"
    "📣 <b>3. What to Tell People:</b>\n"
    "• Share your Giftcard link with friends, classmates &amp; groups.\n"
    "• Tell them: <i>\"Open my Giftcard, tap the Baylight Bot link, click <b>Enter Someone's Hackathon ID</b>, and submit my ID!\"</i>\n\n"
    "⚖️ <b>4. Rules &amp; Judging:</b>\n"
    "• <b>To Participate:</b> Any registered Baylight member can participate (individual or community!).\n"
    "• <b>To Enter an ID:</b> Anyone on Telegram can enter 1 ID (no registration needed).\n"
    "• <b>Key Dates:</b> Jan 5 Official Announcement Meeting • Winners Decided: <b>January 10, 2027</b>.\n\n"
    "🏆 <b>5. In-Depth: Why Join &amp; What Hackathon 1, 2 &amp; 27 Provide:</b>\n"
    "• <b>Hackathon 1 (LIVE):</b> Top Communities win Bounty Prize Pools, Sponsored Campus Events &amp; Startup Incubation; Top Individuals (1st, Top 10, Top 100, Top 1,000) win Bounties, Certificates, Badges &amp; <b>Priority Access to Paid Tech Roles</b>.\n"
    "• <b>Hackathon 2 — Crypto Edition (/hakathon2):</b> Nominate creators, form crypto teams (even 30+ member mini-networks in 30 days qualify) &amp; earn project coin/token rewards and team bounties.\n"
    "• <b>Hackathon 27 — Live Build (/hakathon27):</b> Build &amp; launch your <b>own coin/token</b> with <b>zero upfront fee</b> — full dev/design team, blockchain deployment, community coin rewards &amp; marketing support.\n"
    "• <b>Open Marketing Team (H1 Priority):</b> Post approved content &amp; earn! Min followers: Instagram <b>50+</b>, Facebook <b>100+</b>, X <b>50+</b> (higher reach = higher rewards!).\n\n"
    "🤖 <b>6. Copy &amp; Paste This Prompt Into Any AI to Build Your Site:</b>\n"
    "<pre>Build a responsive single-file Christmas &amp; New Year Giftcard website (HTML/CSS/JS) for Baylight Decentralised Network. "
    "Include festive animations, a warm holiday greeting, a clear section displaying my Unique Event ID [BL-EVT-XXXX], "
    "a prominent button linking to https://t.me/DecentralisedCommunity_Bot?start=hakathon1, and a short guide explaining how "
    "Baylight Hackathons 1, 2 (Crypto) &amp; 27 (Live Build &amp; Coin Launch) give students paid roles, bounties, and project support.</pre>"
)

HACKATHON_REWARDS_TEXT = (
    "🏆 <b>BAYLIGHT — HACKATHONS, REWARDS &amp; THE NEXT BIG OPPORTUNITY</b>\n"
    "<i>Build Connections. Create Projects. Launch Your Own Coin. Grow Together.</i>\n\n"
    "🌐 <b>TRACK 1: TOP COMMUNITIES</b>\n"
    "🥇 <b>#1 Winning Community:</b>\n"
    "• Community Bounty Prize Pool &amp; Official Partner Spotlight\n"
    "• Sponsored Campus Event Support &amp; Brand Collaborations\n"
    "• <b>Priority Startup Incubation</b> &amp; Featured Inter-Campus Status\n"
    "🏅 <b>Top 10 Communities:</b> Verified Chapter Spotlight, Campus Event Grants &amp; Official Recognition\n\n"
    "👤 <b>TRACK 2: TOP INDIVIDUAL BUILDERS</b>\n"
    "🥇 <b>#1 Grand Network Champion:</b>\n"
    "• Individual Bounty Prize + Official Winner Certificate + Champion Badge\n"
    "• <b>Priority Access to Paid Roles</b>, Global Spotlight &amp; Fast-Track Regional/Central Leadership\n"
    "🔥 <b>Top 10 Connectors:</b> Priority Paid Tech Roles, Sponsorships, Bounties &amp; Web3/AI Mentorship\n"
    "🚀 <b>Top 100 Builders:</b> Priority Paid Roles &amp; Internships, Top 100 Badge &amp; Bounty Board Access\n"
    "🌟 <b>Top 1,000 Builders:</b> Contributor Digital Credential, Early Micro-Bounties &amp; Hiring Drops\n\n"
    "⚡ <b>WHY PARTICIPATE IN HACKATHON 1? PRIORITY FOR HACKATHON 2 &amp; HACKATHON 27!</b>\n"
    "Hackathon 1 participants &amp; top connectors unlock <b>priority eligibility</b> for what comes next:\n\n"
    "⛓️ <b>What Hackathon 2 (Crypto Edition) Provides (/hakathon2):</b>\n"
    "• Nominate creators, form crypto project teams &amp; launch real Web3 projects (even 30+ member mini-networks in 30 days qualify!).\n"
    "• Leaders &amp; contributors earn <b>project coin/token rewards, team bounties &amp; campaign rewards</b>.\n\n"
    "🚀 <b>What Hackathon 27 (Live Build) Provides (/hakathon27):</b>\n"
    "• <b>Build &amp; Launch Your Own Coin/Token</b> from your idea with <b>zero upfront Baylight fee</b> (build first, earn first!).\n"
    "• Full support with <b>team formation (devs, designers, marketers), blockchain deployment, community coin rewards, marketing/influencer promotion &amp; project management</b>.\n\n"
    "📢 <b>OPEN MARKETING TEAM — JUST POST &amp; EARN (H1 PRIORITY!):</b>\n"
    "• Free to join, earn first — verified marketing rewards on approved tasks! Higher reach = higher rewards!\n"
    "• <b>Minimum Followers (Small Rewards):</b> Instagram <b>50+</b> • Facebook <b>100+</b> • X (x.com) <b>50+</b>\n"
    "• <b>Communities, YouTube &amp; more:</b> Updating soon!\n\n"
    "📅 <b>Key Dates:</b> Jan 5 Official Announcement Meeting • Jan 10 Hackathon 1 Winners Announced.\n"
    "<i>Subject to verification, eligibility &amp; official terms. No token appreciation promised.</i>"
)

HACKATHON_2_TEXT = (
    "⛓️ <b>HACKATHON 2 — CRYPTO EDITION</b>\n"
    "Status: <b>STARTING SOON</b>\n\n"
    "<i>Build Your Network. Nominate Your Creators. Launch Your Own Crypto Project.</i>\n\n"
    "👥 <b>Who Can Participate:</b>\n"
    "• Existing network members, campus/community leaders, founders of new networks, or nominated creators.\n\n"
    "🌱 <b>Don't Have a Network? Create a Mini-Network!</b>\n"
    "• Build 30+ genuine members within 30 days on WhatsApp, Telegram, or Discord (with member consent) &amp; verify.\n\n"
    "🏢 <b>Big Networks Can Nominate Multiple Creators:</b>\n"
    "• Leaders can nominate multiple creators with unique ideas to form independent teams.\n\n"
    "👑 <b>Network Leaders — Build, Manage &amp; Earn:</b>\n"
    "• Find creators, coordinate developers/marketers/influencers, and earn project token/coin rewards, team bounties &amp; campaign rewards.\n\n"
    "📅 <b>Jan 5:</b> Official Announcement Meeting • <b>Jan 10:</b> Hackathon 1 Winners &amp; Transition."
)

HACKATHON_3_TEXT = (
    "🚀 <b>HACKATHON 27 (/hakathon27) — COMING SOON!</b>\n"
    "<i>Your Idea. Your Coin. Your Community. Your Project.</i>\n\n"
    "🛠️ <b>1. Live Building &amp; Full Team Support:</b> Bring your unique idea &amp; plan — Baylight connects you with developers, designers, marketers &amp; blockchain builders to ship a working prototype.\n"
    "🪙 <b>2. Create Your Own Coin:</b> Full guidance on token concept, blockchain selection, deployment, utility, reward systems &amp; community building.\n"
    "🎁 <b>3. Reward Your Community:</b> Use your coin to reward early contributors, tasks, marketers, influencers &amp; community leaders.\n"
    "📢 <b>4. Marketing &amp; Promotion Support:</b> Official announcements, social campaigns, graphics/videos, influencer collabs &amp; cross-community launches.\n"
    "💰 <b>5. Marketing Team (Earn Through Contribution):</b> Hackathon 1 participants &amp; verified Baylight network members can join as promoters, creators, editors &amp; managers to earn project coins/bounties.\n"
    "🤝 <b>6. Full Project Management:</b> Baylight helps coordinate devs, ops, community &amp; growth.\n"
    "💸 <b>7. No Upfront Payment — Build First, Earn First:</b> Zero upfront Baylight service fee; revenue-share/fees apply only if agreed after launch.\n\n"
    "📅 <b>Jan 5:</b> Official Announcement Meeting • <b>Jan 10:</b> Hackathon 1 Winners.\n"
    "<b>YOU BRING THE IDEA. WE HELP YOU BUILD IT.</b>\n"
    "<i>Subject to verification, eligibility &amp; applicable laws. No token listing or guaranteed return is promised.</i>"
)


async def generate_unique_hackathon_code(session: AsyncSession) -> str:
    for _ in range(25):
        code = f"BL-EVT-{1000 + secrets.randbelow(9000)}"
        exists = (
            await session.execute(
                select(HackathonParticipant.id).where(HackathonParticipant.hackathon_code == code)
            )
        ).scalar_one_or_none()
        if not exists:
            return code
    return f"BL-EVT-{secrets.token_hex(3).upper()}"


async def migrate_legacy_hackathon_codes(session: AsyncSession) -> int:
    """Convert any existing DN-HACK-* codes to BL-EVT-* so no legacy code keeps 'HACK'."""
    rows = (
        await session.execute(
            select(HackathonParticipant).where(HackathonParticipant.hackathon_code.like("DN-HACK-%"))
        )
    ).scalars().all()
    changed = 0
    for part in rows:
        suffix = part.hackathon_code.replace("DN-HACK-", "", 1)
        candidate = f"BL-EVT-{suffix}"
        taken = (
            await session.execute(
                select(HackathonParticipant.id).where(HackathonParticipant.hackathon_code == candidate)
            )
        ).scalar_one_or_none()
        part.hackathon_code = await generate_unique_hackathon_code(session) if taken else candidate
        changed += 1
    if changed:
        await session.commit()
    return changed


async def get_hackathon_participant(
    session: AsyncSession, user_id: str
) -> Optional[HackathonParticipant]:
    return (
        await session.execute(
            select(HackathonParticipant).where(HackathonParticipant.user_id == user_id)
        )
    ).scalar_one_or_none()


async def participate_in_hackathon(
    session: AsyncSession,
    *,
    user: User,
    website_url: str = "",
) -> HackathonParticipant:
    """Register or update any registered user's Hackathon participation & giftcard website URL."""
    active = await get_user_active_membership(session, user.id)
    comm_id = active[1].id if active else None
    part = await get_hackathon_participant(session, user.id)
    clean_url = website_url.strip()
    if clean_url and not clean_url.startswith(("http://", "https://")):
        clean_url = "https://" + clean_url

    if part:
        if comm_id and not part.community_id:
            part.community_id = comm_id
        if clean_url:
            part.website_url = clean_url
        await session.commit()
        await session.refresh(part)
        return part

    code = await generate_unique_hackathon_code(session)
    part = HackathonParticipant(
        user_id=user.id,
        community_id=comm_id,
        hackathon_code=code,
        website_url=clean_url,
        score=0,
    )
    session.add(part)
    await session.commit()
    await session.refresh(part)
    return part


async def submit_hackathon_code_entry(
    session: AsyncSession,
    *,
    voter_telegram_id: int,
    voter_name: str = "Telegram User",
    voter_user: Optional[User] = None,
    hackathon_code: str,
) -> tuple[HackathonParticipant, User]:
    """Allow any user (registered or unregistered) to enter someone else's Unique Hackathon ID once."""
    code_clean = hackathon_code.strip().upper()
    part = (
        await session.execute(
            select(HackathonParticipant).where(func.upper(HackathonParticipant.hackathon_code) == code_clean)
        )
    ).scalar_one_or_none()
    if not part:
        raise ValueError(f"No Hackathon participant found with ID '{code_clean}'.")
    if voter_user and part.user_id == voter_user.id:
        raise ValueError("You cannot enter your own Unique Hackathon ID!")
    owner = (await session.execute(select(User).where(User.id == part.user_id))).scalar_one()
    if owner.telegram_user_id == voter_telegram_id:
        raise ValueError("You cannot enter your own Unique Hackathon ID!")

    existing_vote = (
        await session.execute(select(HackathonVote).where(HackathonVote.voter_telegram_id == voter_telegram_id))
    ).scalar_one_or_none()
    if existing_vote:
        raise ValueError("You have already submitted a Hackathon ID entry!")

    session.add(
        HackathonVote(
            voter_telegram_id=voter_telegram_id,
            voter_name=(voter_user.full_name if voter_user else voter_name) or "Telegram User",
            voter_user_id=voter_user.id if voter_user else None,
            participant_id=part.id,
        )
    )
    part.score += 1
    await session.commit()
    await session.refresh(part)
    return part, owner


async def get_hackathon_overview(session: AsyncSession, user: Optional[User] = None) -> dict[str, Any]:
    """Return hackathon participation status, leaderboard, and community eligibility."""
    is_member = False
    my_part = None
    has_voted = False
    my_voters: list[dict[str, str]] = []
    if user:
        is_member = (await get_user_active_membership(session, user.id)) is not None
        my_part = await get_hackathon_participant(session, user.id)
        has_voted = (
            await session.execute(select(HackathonVote.id).where(HackathonVote.voter_user_id == user.id))
        ).scalar_one_or_none() is not None
        if my_part:
            v_rows = (
                await session.execute(
                    select(HackathonVote, User)
                    .outerjoin(User, User.id == HackathonVote.voter_user_id)
                    .where(HackathonVote.participant_id == my_part.id)
                    .order_by(HackathonVote.created_at.desc())
                )
            ).all()
            my_voters = [
                {
                    "name": vu.full_name if vu else hv.voter_name,
                    "member_id": vu.member_id if vu else f"TG-{hv.voter_telegram_id}",
                    "entered_at": hv.created_at.strftime("%Y-%m-%d %H:%M") if hv.created_at else "",
                }
                for hv, vu in v_rows
            ]

    rows = (
        await session.execute(
            select(HackathonParticipant, User, Community)
            .join(User, User.id == HackathonParticipant.user_id)
            .outerjoin(Community, Community.id == HackathonParticipant.community_id)
            .order_by(HackathonParticipant.score.desc(), HackathonParticipant.created_at.asc())
            .limit(50)
        )
    ).all()

    all_votes_rows = (
        await session.execute(
            select(HackathonVote, User)
            .outerjoin(User, User.id == HackathonVote.voter_user_id)
            .order_by(HackathonVote.created_at.desc())
        )
    ).all()

    part_by_id = {p.id: (p, u) for p, u, _ in rows}
    voters_by_part: dict[str, list[dict[str, str]]] = {}
    supported_by_tg: dict[int, dict[str, str]] = {}
    for hv, vu in all_votes_rows:
        v_name = vu.full_name if vu else hv.voter_name
        v_mid = vu.member_id if vu else f"TG-{hv.voter_telegram_id}"
        voters_by_part.setdefault(hv.participant_id, []).append(
            {
                "name": v_name,
                "member_id": v_mid,
                "entered_at": hv.created_at.strftime("%Y-%m-%d %H:%M") if hv.created_at else "",
            }
        )
        owner_pair = part_by_id.get(hv.participant_id)
        if owner_pair:
            op, ou = owner_pair
            supported_by_tg[hv.voter_telegram_id] = {
                "hackathon_code": op.hackathon_code,
                "owner_name": ou.full_name,
                "owner_member_id": ou.member_id,
            }

    leaderboard = [
        {
            "id": p.id,
            "hackathon_code": p.hackathon_code,
            "member_id": u.member_id,
            "name": u.full_name,
            "community_name": c.name if c else "Independent",
            "website_url": p.website_url,
            "score": p.score,
            "voters": voters_by_part.get(p.id, []),
            "supported": supported_by_tg.get(u.telegram_user_id),
        }
        for p, u, c in rows
    ]

    comm_rows = (
        await session.execute(
            select(Community.name, Community.community_code, func.sum(HackathonParticipant.score).label("total_score"))
            .join(Community, Community.id == HackathonParticipant.community_id)
            .group_by(Community.id, Community.name, Community.community_code)
            .order_by(func.sum(HackathonParticipant.score).desc())
            .limit(10)
        )
    ).all()
    community_leaderboard = [
        {"name": cname, "community_code": ccode or "", "score": int(cscore or 0)}
        for cname, ccode, cscore in comm_rows
    ]

    return {
        "title": HACKATHON_TITLE,
        "winner_date": HACKATHON_1_DEADLINE,
        "hackathon_2": {
            "title": HACKATHON_2_TITLE,
            "status": HACKATHON_2_STATUS,
            "description": "Build Your Network, Nominate Creators & Launch Your Own Crypto Project (30+ members / 30 days mini-network eligible; Jan 5 meeting).",
            "repo_url": "",
        },
        "hackathon_3": {
            "title": HACKATHON_3_TITLE,
            "status": HACKATHON_3_STATUS,
            "description": "Live Build & Launch Your Own Coin (/hakathon27): Full team, blockchain/token launch, marketing & project management support with zero upfront fee.",
        },
        "is_community_member": is_member,
        "has_voted": has_voted,
        "my_participation": (
            {
                "hackathon_code": my_part.hackathon_code,
                "website_url": my_part.website_url,
                "score": my_part.score,
                "voters": my_voters,
            }
            if my_part
            else None
        ),
        "leaderboard": leaderboard,
        "community_leaderboard": community_leaderboard,
    }
