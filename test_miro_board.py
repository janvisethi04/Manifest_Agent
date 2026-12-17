"""Regression tests for the editable post-call Miro board."""
import asyncio
import json
from pathlib import Path
from datetime import datetime, timezone
from struct import unpack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import requests

import board_artwork
import board_poster
import memory
import miro_board
import recommendations
import server


PROFILE = {
    "user_name": "Maya <QA>",
    "questionnaire": {
        "q_2027_goal": "Teach free Saturday pottery classes.",
        "pride_2026": "Helped three beginners finish their first mugs.",
        "people_support": "My sister Nisha and my pottery mentor Jo.",
        "next_prototype": "Invite three neighbors to a practice workshop.",
    },
}

CONFIRMED_NAME = [
    {"role": "hero", "text": "For your board, I heard Maya in the Blue Apron. Did I get that right?"},
    {"role": "user", "text": "Yes, that's right."},
]


class MiroPublicationTests(unittest.TestCase):
    def setUp(self):
        self.board_data = miro_board.extract_manifestation_board("", PROFILE)
        self.http = Mock()
        self.post = self.http.post
        self.post.side_effect = self.respond
        self.http.get.return_value.json.return_value = {"policy": {"sharingPolicy": miro_board.PRIVATE_SHARING_POLICY}}
        session_patch = patch.object(miro_board.requests, "Session")
        self.addCleanup(session_patch.stop)
        session_patch.start().return_value.__enter__.return_value = self.http
        # Default every test to the sticky-note fallback path (no real browser launch in the suite);
        # the poster success path gets its own dedicated tests below with this patch overridden.
        poster_patch = patch.object(
            miro_board.board_poster, "render_board_poster", side_effect=RuntimeError("no browser in tests"),
        )
        self.addCleanup(poster_patch.stop)
        poster_patch.start()

    @staticmethod
    def respond(url, **kwargs):
        result = Mock()
        result.json.return_value = (
            {"id": "board="} if url.endswith("/boards")
            else {"id": "frame-1"} if url.endswith("/frames")
            else {}
        )
        return result

    def test_miro_payloads_keep_content_and_artwork_independently_editable(self):
        with patch.object(miro_board, "_generate_image", return_value=(b"image", "image/png")) as generate:
            publication = miro_board.create_miro_board("test-token", self.board_data, "test-key")

        self.assertEqual(publication.url, "https://miro.com/app/board/board=/")
        self.assertEqual(publication.images_added, ("scene", "avatar"))
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(self.post.call_args_list[0].kwargs["json"]["policy"]["sharingPolicy"],
                         miro_board.PRIVATE_SHARING_POLICY)
        for call in generate.call_args_list:
            self.assertIn("Saturday pottery classes", call.args[1])

        frame = self.post.call_args_list[1].kwargs["json"]
        self.assertEqual(frame["style"]["fillColor"], miro_board.KRAFT_BACKGROUND)
        panel = self.post.call_args_list[2]
        self.assertTrue(panel.args[0].endswith("/shapes"))
        self.assertEqual(panel.kwargs["json"]["style"]["fillColor"], miro_board.KRAFT_PANEL)
        self.assertEqual(panel.kwargs["json"]["parent"]["id"], "frame-1")
        item_calls = self.post.call_args_list[3:-2]
        items = [call.kwargs["json"] for call in item_calls]
        # Title + optional "future self" line are plain text; the affirmation is now a large central
        # sticky note (the focal point), so the goal-card sticky count gains one over the old layout.
        # A trailing "Go Deeper" CTA card is always appended last, adding one more sticky note.
        self.assertEqual(sum(call.args[0].endswith("/texts") for call in item_calls), 2)
        self.assertEqual(sum(call.args[0].endswith("/sticky_notes") for call in item_calls), 7)
        self.assertTrue(all(item["parent"]["id"] == "frame-1" for item in items))
        self.assertTrue(all(set(item["position"]) == {"x", "y"} for item in items))
        self.assertIn("Maya &lt;QA&gt;", items[0]["data"]["content"])
        affirmation_item = next(item for item in items if "My 2027 Affirmation" in item["data"]["content"])
        self.assertEqual(affirmation_item["style"]["fillColor"], miro_board.AFFIRMATION_FOCAL_COLOR)
        self.assertEqual(affirmation_item["position"], {"x": miro_board.CENTER_X, "y": miro_board.CENTER_Y})
        self.assertIn("Invite three neighbors", json.dumps(items))
        self.assertIn("Go Deeper", items[-1]["data"]["content"])

        uploads = [call.kwargs["files"] for call in self.post.call_args_list[-2:]]
        self.assertEqual([upload["resource"][0] for upload in uploads], ["scene.png", "avatar.png"])
        for upload in uploads:
            metadata = json.loads(upload["data"][1])
            self.assertEqual(metadata["parent"]["id"], "frame-1")
            self.assertEqual(set(metadata["position"]), {"x", "y"})
            self.assertTrue(metadata["data"]["altText"])

    def test_board_contents_are_not_published_when_privacy_cannot_be_verified(self):
        self.http.get.return_value.json.return_value = {"policy": {"sharingPolicy": {"access": "view"}}}
        with self.assertRaisesRegex(miro_board.MiroRequestError, "confirm that the board is private"):
            miro_board.create_miro_board("test-token", self.board_data)
        self.assertEqual(self.post.call_count, 1)
        self.http.delete.assert_called_once()

    def test_failed_image_keeps_the_other_image_and_the_editable_board(self):
        def generate(_, __, aspect_ratio):
            if aspect_ratio == "3:2":
                raise ValueError("No image")
            return b"avatar", "image/jpeg"

        with patch.object(miro_board, "_generate_image", side_effect=generate), \
                patch.object(miro_board, "generate_illustrations", return_value={}):
            publication = miro_board.create_miro_board("test-token", self.board_data, "test-key")
        self.assertEqual(publication.images_added, ("avatar",))
        self.assertEqual(publication.image_errors, ("scene: ValueError",))
        self.assertEqual(self.post.call_args.kwargs["files"]["resource"][0], "avatar.jpg")
        self.http.delete.assert_not_called()

    def test_image_quota_failure_uploads_personalized_fallback_artwork(self):
        class QuotaError(Exception):
            code = 429

        with patch.object(miro_board, "_generate_image", side_effect=QuotaError()):
            publication = miro_board.create_miro_board("test-token", self.board_data, "test-key", illustration_fallback=True)

        self.assertEqual(publication.images_added, ("scene", "avatar"))
        self.assertEqual(publication.illustrated_images, ("scene", "avatar"))
        self.assertEqual(publication.image_errors, ())
        uploads = [call.kwargs["files"]["resource"][1] for call in self.post.call_args_list[-2:]]
        self.assertTrue(all(image.startswith(b"\x89PNG\r\n\x1a\n") for image in uploads))
        self.assertEqual([unpack(">II", image[16:24]) for image in uploads], [(900, 600), (720, 720)])

    def test_local_artwork_changes_with_the_goal_and_mentioned_outfit_color(self):
        pottery = board_artwork.generate_illustrations("Pottery classes in a blue apron", ("scene", "avatar"))
        music = board_artwork.generate_illustrations("Music and guitar", ("scene",))
        green = board_artwork.generate_illustrations("Pottery classes in a green apron", ("avatar",))
        self.assertNotEqual(pottery["scene"], music["scene"])
        self.assertNotEqual(pottery["avatar"], green["avatar"])

    def test_explicit_need_prioritizes_verified_resource_alongside_goal(self):
        board = miro_board.extract_manifestation_board("", {"questionnaire": {
            "roar_2027": "Build an AI company where people feel heard.",
        }}, [{"role": "user", "text": "Can you help me get better at expressing my ideas?"}])
        with patch.object(recommendations, "datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 8, tzinfo=timezone.utc)
            items = recommendations.recommend(board["movie_scene"], board["editorial"]["support_requests"])
        self.assertEqual(items[0]["id"], "public-speaking")
        self.assertIn("agents-sdk-python", {item["id"] for item in items})

    def test_two_profiles_have_distinct_palettes_quotes_and_artwork_without_gemini(self):
        first = miro_board.extract_manifestation_board("", PROFILE, [
            {"role": "user", "text": "I want a purple board and a blue apron. My board quote is Keep making room for beginners."},
        ])
        second = miro_board.extract_manifestation_board("", {
            "user_name": "Riya",
            "questionnaire": {"q_2027_goal": "Play an acoustic set on a stage in a green jacket."},
        }, [{"role": "user", "text": "My board should be teal. My affirmation is My songs deserve a stage."}])

        boards = []
        for board in (first, second):
            self.post.reset_mock()
            publication = miro_board.create_miro_board("test-token", board, illustration_fallback=True)
            self.assertEqual(publication.illustrated_images, ("scene", "avatar"))
            calls = self.post.call_args_list
            affirmation_call = next(
                call for call in calls
                if call.args and call.args[0].endswith("/sticky_notes")
                and "My 2027 Affirmation" in call.kwargs["json"]["data"]["content"]
            )
            boards.append((
                calls[1].kwargs["json"]["style"]["fillColor"],
                affirmation_call.kwargs["json"]["data"]["content"],
                [call.kwargs["files"]["resource"][1] for call in calls[-2:]],
            ))
        self.assertEqual(first["design_preferences"], {"outfit": "blue apron", "palette": "purple"})
        self.assertEqual(second["design_preferences"], {"outfit": "green jacket", "palette": "teal"})
        # Frame background is now a fixed warm kraft tone for every board (the scrapbook look);
        # personalization still shows up via sticky-note colors and artwork, asserted below.
        self.assertEqual([board[0] for board in boards], [miro_board.KRAFT_BACKGROUND, miro_board.KRAFT_BACKGROUND])
        self.assertIn("Keep making room for beginners", boards[0][1])
        self.assertIn("My songs deserve a stage", boards[1][1])
        self.assertNotEqual(boards[0][2][0], boards[1][2][0])
        self.assertNotEqual(boards[0][2][1], boards[1][2][1])

    def test_gemini_image_bytes_are_returned_without_a_temporary_file(self):
        png = board_artwork.generate_illustrations("A pottery studio", ("scene",))["scene"]
        response = SimpleNamespace(parts=[
            SimpleNamespace(inline_data=None),
            SimpleNamespace(inline_data=SimpleNamespace(mime_type="image/png", data=png)),
        ])
        with patch.object(miro_board.genai, "Client") as factory:
            sdk = factory.return_value.__enter__.return_value
            sdk.models.generate_content.return_value = response
            image = miro_board._generate_image("test-key", "A pottery studio", "3:2")
        self.assertEqual(image, (png, "image/png"))
        config = sdk.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(config.image_config.aspect_ratio, "3:2")

    def test_failed_goal_cards_remove_the_incomplete_board(self):
        def respond(url, **kwargs):
            if url.endswith("/sticky_notes"):
                raise requests.HTTPError("Invalid item")
            return self.respond(url, **kwargs)

        self.post.side_effect = respond
        with self.assertRaises(requests.HTTPError):
            miro_board.create_miro_board("test-token", self.board_data)
        self.assertTrue(self.http.delete.call_args.args[0].endswith("/boards/board%3D"))

    def test_board_failure_identifies_the_rejected_operation_without_raw_body(self):
        response = Mock(status_code=403, text="internal diagnostic")
        response.raise_for_status.side_effect = requests.HTTPError()
        response.json.return_value = {"code": "access_denied"}
        self.post.side_effect = None
        self.post.return_value = response
        with self.assertRaisesRegex(miro_board.MiroRequestError, r"boards \(HTTP 403, access_denied\)"):
            miro_board.create_miro_board("test-token", self.board_data)


class BoardConversationTests(unittest.TestCase):
    def test_dynamic_sections_render_instead_of_fixed_facet_cards(self):
        board = {
            "movie_scene": "A quiet studio with wheels turning and warm light.",
            "dynamic_sections": [
                {"heading": "Building My AI Studio", "content": "I want to launch a studio that teaches beginners."},
                {"heading": "Evenings With My Kid", "content": "I set aside every evening to be fully present with her."},
            ],
            "facets": {"meaning_and_horizon": "Should never appear", "people_and_authority": "Should never appear"},
            "editorial": {"ritual": "Should never appear", "gift": "Should never appear"},
            "grounding_story": "Should never appear",
        }
        goals = miro_board._goal_cards(board)
        titles = [title for title, _, _, _ in goals]
        self.assertIn("Building My AI Studio", titles)
        self.assertIn("Evenings With My Kid", titles)
        self.assertIn("My Vision", titles)
        self.assertNotIn("My 2027 Goals", titles)
        self.assertNotIn("My Daily Ritual", titles)
        self.assertFalse(any("Should never appear" in detail for _, detail, _, _ in goals))

    def test_empty_dynamic_sections_falls_back_to_fixed_facet_cards(self):
        board = {
            "dynamic_sections": [],
            "facets": {"meaning_and_horizon": "Teach free pottery classes on Saturdays."},
            "editorial": {},
        }
        goals = miro_board._goal_cards(board)
        titles = [title for title, _, _, _ in goals]
        self.assertIn("My 2027 Goals", titles)

    def test_privacy_hold_withholds_direct_image_and_publication_operations(self):
        board = {"generation_mode": "privacy_hold", "movie_scene": "Confidential detail."}
        with patch.object(miro_board, "generate_asset") as generate, patch.object(miro_board.requests, "Session") as client:
            self.assertEqual(miro_board.generate_board_photos(board, "test-key"), ({}, {}))
            with self.assertRaises(miro_board.MiroRequestError):
                miro_board.create_miro_board("fixture", board, "test-key")
            generate.assert_not_called()
            client.assert_not_called()

    def test_unresolved_spoken_share_exclusions_hold_before_synthesis(self):
        for request in (
            "Please don't share my old job on the board.",
            "Do not publish my old address on the board.",
            "Meri purani job board par mat likhna.",
        ):
            with self.subTest(request=request), patch.object(miro_board.genai, "Client") as model:
                board = miro_board.extract_manifestation_board("test-key", PROFILE, [{"role": "user", "text": request}])
                self.assertEqual(board["generation_mode"], "privacy_hold")
                model.assert_not_called()

    def test_editorial_evidence_uses_corrected_user_turns_and_clean_calendar_sources(self):
        profile = {"questionnaire": {
            "q_2026_highlight": "I completed a course.",
            "roar_2027": "I want to create a painting studio.",
        }}
        transcript = [
            {"role": "hero", "text": "You were a famous painter."},
            {"role": "user", "text": "Actually, I want to teach pottery. I need a mentor."},
            {"role": "user", "text": "My board quote is Make room to learn."},
        ]
        evidence = miro_board.extract_manifestation_board("", profile, transcript)["evidence"]
        self.assertEqual(evidence["sections"]["proud_2026"]["sources"],
                         [{"kind": "calendar", "prompt": "q_2026_highlight"}])
        self.assertEqual(evidence["sections"]["2027_goal"],
                         {"text": "teach pottery", "sources": [{"kind": "user_turn", "turn": 1}]})
        self.assertEqual(evidence["sections"]["user_quote"]["text"], "Make room to learn")
        self.assertEqual(evidence["support_assessment"]["pathway"], "additional_support_requested")
        self.assertNotIn("famous painter", str(evidence))

    def test_support_assessment_respects_a_later_withdrawal_and_records_constraints(self):
        transcript = [
            {"role": "user", "text": "I need a mentor. I've worked with Python."},
            {"role": "user", "text": "I no longer need a mentor. I only have one hour each week."},
        ]
        evidence = miro_board.extract_manifestation_board("", {"questionnaire": {
            "roar_2027": "Teach coding to beginners.", "q_2027_blocker": "I only have one hour each week.",
        }}, transcript)["evidence"]
        assessment = evidence["support_assessment"]
        self.assertEqual(assessment["pathway"], "baseline")
        self.assertEqual(assessment["signals"]["practical_constraints"], [{"kind": "user_turn", "turn": 1}])
        self.assertEqual(assessment["signals"]["additional_support_declined"], [{"kind": "user_turn", "turn": 1}])
        self.assertIn("blocker_2027", evidence["sections"])
        self.assertEqual(evidence["copy"]["affirmation"]["kind"], "generated_affirmation")

    def test_road_trip_timing_and_skipped_facets_publish_only_usable_cards(self):
        profile = {"user_name": "Maya", "questionnaire": {
            "q_2027_goal": "A road trip with my family.",
            "next_prototype": "Not yet.",
            "time_energy": "",
        }}
        timing = {"role": "user", "text": "I want to take our family road trip in July 2027."}
        alternate = {"role": "user", "text": "At our first stop I want us to have a picnic by the lake."}
        for key in ("", "key"):
            with self.subTest(key=key), patch.object(miro_board.genai, "Client") as client:
                model = client.return_value.__enter__.return_value.models.generate_content
                model.return_value = SimpleNamespace(text=json.dumps({
                    "movie_scene": "A family picnic by the lake.",
                    "facets": {"time_and_energy": "No time or energy details shared yet.",
                               "unknowns_and_edges": "Decide on the specific timing for the trip.",
                               "friction_and_reality": "I don't want to answer your questions"},
                }))
                shared = miro_board.extract_manifestation_board(key, profile, [timing])
                self.assertIn("July 2027", shared["facets"]["time_and_energy"])
                self.assertEqual(shared["facets"]["unknowns_and_edges"], "")
                self.assertIn("Creative Rhythm", json.dumps(miro_board._goal_cards(shared)))

                model.return_value = SimpleNamespace(text=json.dumps({
                    "movie_scene": "A family picnic by the lake.",
                    "facets": {"time_and_energy": "The trip is planned for July.",
                               "unknowns_and_edges": "Book the trip.",
                               "friction_and_reality": "I don't want to answer your questions"},
                }))
                skipped = miro_board.extract_manifestation_board(key, profile, [
                    {"role": "user", "text": "Let's skip the dates and the next step."},
                    alternate,
                ])
                rendered = json.dumps(miro_board._goal_cards(skipped)) + json.dumps(miro_board._board_items(skipped, "frame"))
                for missing in ("Creative Rhythm", "My First Step", "Friction &amp; Reality", "Not yet"):
                    self.assertNotIn(missing, rendered)
                self.assertIn("picnic by the lake", rendered)
                self.assertEqual(miro_board._stated_next_step([
                    {"role": "hero", "text": "What's your first step?"},
                    {"role": "user", "text": "Pack snacks for everyone."},
                ]), "Pack snacks for everyone.")

    def test_spoken_name_and_relative_privacy_in_model_and_fallback(self):
        profile = {
            "user_name": "Maya",
            "questionnaire": {
                "people_support": "My brother Arjun Sharma would come to the studio.",
                "q_2027_goal": "Hosting free pottery classes with Arjun.",
            },
        }
        transcript = [
            {"role": "user", "text": "I'd call her Maya in the blue apron."},
            *CONFIRMED_NAME,
            {"role": "user", "text": "Please keep my brother's name off the board."},
        ]
        with patch.object(miro_board.genai, "Client") as client:
            generate = client.return_value.__enter__.return_value.models.generate_content
            generate.return_value = SimpleNamespace(text=json.dumps({
                "character_name": "Maya the Potter",
                "facets": {"people_and_authority": "Arjun will be there."},
                "affirmation": "Arjun and I can teach beginners.",
                "movie_scene": "Teaching pottery with ARJUN.",
            }))
            generated = miro_board.extract_manifestation_board("key", profile, transcript)
            self.assertNotRegex(generate.call_args.kwargs["contents"], r"(?i)arjun|sharma")
        fallback = miro_board.extract_manifestation_board("", profile, transcript)
        self.assertEqual([board["generation_mode"] for board in (generated, fallback)], ["model", "fallback"])
        for board in (generated, fallback):
            self.assertEqual(board["character_name"], "Maya in the Blue Apron")
            self.assertNotRegex(json.dumps(board), r"(?i)arjun|sharma")
            self.assertIn("my brother", board["facets"]["people_and_authority"].lower())
            items = json.dumps(miro_board._board_items(board, "frame")) + json.dumps(miro_board._goal_cards(board))
            self.assertIn("Future Self", items)
            self.assertIn("Maya in the Blue Apron", items)
            self.assertNotRegex(items, r"(?i)arjun|sharma")

    def test_unresolved_exclusion_uses_the_fallback_without_forwarding_personal_context(self):
        profile = {
            "user_name": "Maya",
            "questionnaire": {"people_support": "My brother arjun would come."},
        }
        transcript = [
            {"role": "user", "text": "I'd call her Maya in the Blue Apron."},
            *CONFIRMED_NAME,
            {"role": "user", "text": "Keep my brother's and my mentor's names off the board."},
        ]
        with patch.object(miro_board.genai, "Client") as client:
            board = miro_board.extract_manifestation_board("key", profile, transcript)
            client.assert_not_called()
        self.assertEqual(board["generation_mode"], "fallback")
        self.assertEqual(board["character_name"], "Maya in the Blue Apron")
        self.assertNotRegex(json.dumps(board), r"(?i)arjun")

    def test_model_retry_only_receives_redacted_content(self):
        profile = {"user_name": "Maya", "questionnaire": {"people_support": "My brother Arjun helped."}}
        transcript = [{"role": "user", "text": "Please keep my brother's name off the board."}]
        with patch.object(miro_board.genai, "Client") as client:
            generate = client.return_value.__enter__.return_value.models.generate_content
            generate.side_effect = [TimeoutError(), SimpleNamespace(text='{"facets": {}}')]
            board = miro_board.extract_manifestation_board("key", profile, transcript)
        self.assertEqual(board["generation_mode"], "model")
        self.assertEqual(generate.call_count, 2)
        for attempt in generate.call_args_list:
            self.assertNotIn("Arjun", attempt.kwargs["contents"])

    def test_calendar_answers_reach_hero_and_respect_board_name_privacy(self):
        answers = {
            "start_2026": "I took a ceramics class.",
            "role_or_context": "I work as a part-time ceramics teacher.",
            "q_2026_highlight": "I taught a pottery class.",
            "thankful_before_july": "My sister Nisha and my mentor Leena",
            "ritual_2026": "A morning walk",
            "gift_2026": "Confidence",
            "q_2027_goal": "Open a studio.",
            "q_2027_blocker": "I don't have a kiln of my own.",
            "q_priority": "Finding a reliable mentor.",
        }
        prompt = server.build_system_instruction(questionnaire=answers)
        for answer in answers.values():
            self.assertIn(answer, prompt)

        profile = {"user_name": "Maya", "questionnaire": answers}
        board = miro_board.extract_manifestation_board("", profile, [])
        self.assertEqual(board["reflection"]["past_pride"], answers["q_2026_highlight"])
        self.assertIn("Nisha", board["facets"]["people_and_authority"])
        self.assertIn("Leena", board["facets"]["people_and_authority"])

        private_board = miro_board.extract_manifestation_board("", profile, [
            {"role": "user", "text": "No names on my board."},
        ])
        self.assertFalse(private_board["facets"]["people_and_authority"])
        self.assertNotRegex(json.dumps(private_board), r"(?i)nisha|leena")

    def test_daily_quota_skips_exhausted_model_and_preserves_structured_backup(self):
        class QuotaError(Exception):
            code = 429
            details = {"error": {"details": [{
                "@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "9353s",
            }]}}

        response = SimpleNamespace(text='{"facets":{}}')
        with (
            patch.object(miro_board, "monotonic", return_value=100),
            patch.object(miro_board, "board_model_retry_after", {}),
            patch.object(miro_board.genai, "Client") as client,
        ):
            generate = client.return_value.__enter__.return_value.models.generate_content
            generate.side_effect = [QuotaError(), response, response]
            first = miro_board.extract_manifestation_board("key", PROFILE)
            second = miro_board.extract_manifestation_board("key", PROFILE)
            self.assertEqual(miro_board.board_model_retry_after[miro_board.BOARD_TEXT_MODELS[0]], 9453)

        primary, backup = miro_board.BOARD_TEXT_MODELS
        self.assertEqual([call.kwargs["model"] for call in generate.call_args_list], [primary, backup, backup])
        self.assertEqual(first["generation_model"], backup)
        self.assertEqual(second["generation_mode"], "model")
        config = generate.call_args.kwargs["config"]
        self.assertIn("facets", config.response_json_schema["required"])
        self.assertEqual(client.call_args.kwargs["http_options"].retry_options.attempts, 1)

    def test_only_an_accepted_suggestion_or_latest_user_choice_is_saved(self):
        transcript = [
            {"role": "hero", "text": "How about Maya the Potter?"},
            {"role": "user", "text": "Tell me more."},
        ]
        self.assertEqual(miro_board.chosen_character_name(transcript), "")
        transcript += [
            {"role": "hero", "text": "How about Maya the Potter?"},
            {"role": "user", "text": "Yes, let's use that name."},
        ]
        self.assertEqual(miro_board.chosen_character_name(transcript), "Maya the Potter")
        transcript.append({"role": "user", "text": "Actually, I'd call her Maya in the Blue Apron."})
        self.assertEqual(miro_board.chosen_character_name(transcript), "")
        transcript += [
            {"role": "hero", "text": "For your board, I heard Out in the Blue Apron. Did I get that right?"},
            {"role": "user", "text": "No, I said Maya in the Blue Apron."},
        ]
        self.assertEqual(miro_board.chosen_character_name(transcript), "")
        transcript += CONFIRMED_NAME
        self.assertEqual(miro_board.chosen_character_name(transcript), "Maya in the Blue Apron")
        transcript.append({"role": "user", "text": "I call her Maya in the Green Apron."})
        self.assertEqual(miro_board.chosen_character_name(transcript), "")

    def test_call_prompt_asks_for_missing_details_without_repeating_questionnaire_answers(self):
        prompt = server.build_system_instruction(questionnaire=PROFILE["questionnaire"])
        self.assertIn("Make their future more vivid when they want to explore it", prompt)
        self.assertIn("Do not append a question or bridge", prompt)
        self.assertIn("without asking the user to repeat them", prompt)
        self.assertIn("only after the user explicitly says they're done or the app signals the call deadline", prompt)
        self.assertIn("A single relevant follow-up can help when they want to explore the story", prompt)
        self.assertIn("give one concrete next step", prompt)
        self.assertIn("Their latest explicit correction", prompt)
        self.assertIn("make the imagined viewpoint explicit in the same turn", prompt)

    def test_confirmed_name_preserves_title_connectors_and_written_support_spelling(self):
        profile = {"user_name": "Maya", "questionnaire": {"people_support": "My sister Lena would be first."}}
        transcript = [
            {"role": "user", "text": "My sister Lina supported me."},
            {"role": "hero", "text": "For your board, I heard Maya At The Lantern Piano. Did I get that right?"},
            {"role": "user", "text": "Yes, that's right."},
        ]
        with patch.object(miro_board.genai, "Client") as client:
            model = client.return_value.__enter__.return_value.models.generate_content
            model.return_value = SimpleNamespace(text='{"facets":{"people_and_authority":"My sister Lena supported me."}}')
            board = miro_board.extract_manifestation_board("key", profile, transcript)
            prompt = model.call_args.kwargs["contents"]
        self.assertEqual(board["character_name"], "Maya at the Lantern Piano")
        self.assertIn("My sister Lena supported me.", prompt)
        self.assertNotIn("Lina", prompt)
        self.assertIn("Lena", board["facets"]["people_and_authority"])
        self.assertEqual(miro_board.use_written_support_names(
            "My sister Lena helped.", ["Actually, my sister Lina has a different spelling.", "My brother Lina cheered."]
        ), ["Actually, my sister Lina has a different spelling.", "My brother Lina cheered."])

    def test_legacy_questionnaire_noise_stays_out_of_hero_and_miro(self):
        answers = {
            "q_2027_goal": "Teach free Saturday pottery classes. hbfhrbfhkbgf",
            "pride_2026": "ASDFGHJKL",
            "people_support": "jkjhgftr",
            "future_self": "qqqqqq",
            "next_prototype": "asdjkasdh",
            "thinking_style": "   ",
        }
        profile = {**PROFILE, "questionnaire": answers}
        prompt = server.build_system_instruction(questionnaire=answers)
        self.assertIn("Teach free Saturday pottery classes.", prompt)
        self.assertIn("Treat omitted answers as open", prompt)

        with patch.object(miro_board.genai, "Client") as client:
            model = client.return_value.__enter__.return_value.models.generate_content
            model.return_value = SimpleNamespace(text='{"facets":{"meaning_and_horizon":"Teach pottery."}}')
            board = miro_board.extract_manifestation_board("key", profile)
            model_prompt = model.call_args.kwargs["contents"]
        self.assertEqual(board["generation_mode"], "model")
        fallback = miro_board.extract_manifestation_board("", profile)
        self.assertIn("Teach free Saturday pottery classes.", fallback["movie_scene"])
        for value in answers.values():
            if value.strip():
                noise = value.split()[-1]
                self.assertNotIn(noise, prompt)
                self.assertNotIn(noise, model_prompt)
                for candidate in (board, fallback):
                    rendered = json.dumps(miro_board._board_items(candidate, "frame")) + json.dumps(miro_board._goal_cards(candidate))
                    self.assertNotIn(noise, rendered)

    def test_cold_live_config_keeps_manifest_knowledge_separate_from_persona(self):
        texts = [part.text for part in server.build_live_config().system_instruction.parts]
        persona = next(t for t in texts if "WHO YOU ARE & HOW YOU SPEAK" in t)
        knowledge = next(t for t in texts if "WHAT YOU KNOW ABOUT MANIFEST 2027" in t)
        self.assertNotIn("WHAT YOU KNOW ABOUT MANIFEST 2027", persona)
        self.assertIn("a personal visual board", knowledge)
        self.assertIn("even with no profile or questionnaire", knowledge)

    def test_board_keeps_user_reflections_without_using_them_as_miro_card_content(self):
        response = SimpleNamespace(text=json.dumps({
            "facets": {},
            "reflection": {"emotion_words": "Relieved", "requests": "Keep family details off the board."},
        }))
        with patch.object(miro_board.genai, "Client") as client:
            client.return_value.__enter__.return_value.models.generate_content.return_value = response
            board = miro_board.extract_manifestation_board("key", PROFILE)
        self.assertEqual(board["reflection"]["emotion_words"], "Relieved")
        self.assertEqual(board["reflection"]["skipped"], "")
        rendered = json.dumps(miro_board._board_items(board, "frame")) + json.dumps(miro_board._goal_cards(board))
        self.assertNotIn(board["reflection"]["requests"], rendered)

    def test_last_stated_call_action_and_time_survive_the_board_fallback(self):
        transcript = [
            {"role": "user", "text": "I could start by cleaning the worktable."},
            {"role": "hero", "text": "My next step is suggesting a new class."},
            {"role": "user", "text": "Maybe the only next step is texting three neighbors this weekend."},
            {"role": "hero", "text": "My next step is starting a studio."},
        ]
        board = miro_board.extract_manifestation_board("", PROFILE, transcript)
        self.assertEqual(board["facets"]["unknowns_and_edges"], "texting three neighbors this weekend")

    def test_board_fallback_keeps_concrete_call_evidence_and_named_feelings(self):
        transcript = [
            {"role": "hero", "text": "Maybe Maya's sister was there."},
            {"role": "user", "text": "Last December the clay kept collapsing. I sat with three beginners until they finished their mugs. I felt relieved and proud."},
            {"role": "user", "text": "Call that version of me Maya in the Blue Apron. Let's skip discussing prices."},
            *CONFIRMED_NAME,
        ]
        board = miro_board.extract_manifestation_board("", PROFILE, transcript)
        self.assertIn("finished their mugs", board["grounding_story"])
        self.assertEqual(board["character_name"], "Maya in the Blue Apron")
        self.assertEqual(board["reflection"]["emotion_words"], "relieved and proud")
        self.assertEqual(board["reflection"]["past_people"], "")
        self.assertEqual(board["reflection"]["skipped"], "discussing prices")

    def test_grounding_card_preserves_both_actions_when_model_summary_drops_one(self):
        context = "I felt that way once at a community center concert last autumn."
        action = "I lost my sheet music and played from memory."
        outcome = "Afterward I helped a little boy find his first three notes."
        with patch.object(miro_board.genai, "Client") as client:
            model = client.return_value.__enter__.return_value.models.generate_content
            model.return_value = SimpleNamespace(text=json.dumps({
                "grounding_story": outcome,
                "facets": {},
            }))
            for user_lines in ([f"{context} {action} {outcome}"], [context, f"{action} {outcome}"], [
                f"{context} {action}", outcome,
            ]):
                with self.subTest(user_lines=user_lines):
                    transcript = [{"role": "user", "text": line} for line in user_lines]
                    for api_key, mode in (("key", "model"), ("", "fallback")):
                        board = miro_board.extract_manifestation_board(api_key, PROFILE, transcript)
                        self.assertEqual(board["generation_mode"], mode)
                        card = next(detail for title, detail, _, _ in miro_board._goal_cards(board)
                                    if title == "My 2026 Courage")
                        self.assertIn("played from memory", card)
                        self.assertIn("first three notes", card)


class ClosingCTACardTests(unittest.TestCase):
    def test_cta_card_is_always_last_with_fixed_facets(self):
        board = {"facets": {"meaning_and_horizon": "Open a studio."}, "editorial": {}}
        cards = miro_board._goal_cards(board)
        self.assertEqual(cards[-1][0], "Go Deeper")
        self.assertEqual(cards[0][0], "My 2027 Goals")

    def test_cta_card_is_the_only_card_when_board_is_empty(self):
        cards = miro_board._goal_cards({"facets": {}, "editorial": {}})
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0][0], "Go Deeper")

    def test_cta_card_is_last_with_seven_dynamic_sections(self):
        board = {
            "dynamic_sections": [
                {"heading": f"Theme {i}", "content": f"Detail about theme {i}."} for i in range(7)
            ],
        }
        cards = miro_board._goal_cards(board)
        self.assertEqual(len(cards), 8)
        self.assertEqual(cards[-1][0], "Go Deeper")

    def test_bento_layout_has_a_hand_tuned_template_for_eight_cards(self):
        hero_rect, card_rects = board_poster._bento_layout(8, 0, 0, 1400, 800)
        self.assertEqual(len(card_rects), 8)
        self.assertIn(8, board_poster._BENTO_TEMPLATES)


class PostCallBoardTests(unittest.IsolatedAsyncioTestCase):
    async def test_onboarding_keeps_short_answers_and_clears_replaced_noise(self):
        email = "maya@example.com"
        answers = {
            "pride_2026": "MBA",
            "q_2027_goal": "Teaching",
            "people_support": "मेरी बहन",
            "next_prototype": "15 minutes",
        }
        with TemporaryDirectory() as profiles, patch.object(memory, "SESSIONS_DIR", Path(profiles)):
            memory._profile_path(email).write_text(
                json.dumps({"questionnaire": {**answers, "future_self": "qzxvbnmp"}}), encoding="utf-8"
            )
            self.assertEqual((await server.get_user_profile(email))["questionnaire"], answers)
            saved = await server.save_onboarding(server.OnboardingPayload(
                email=email, user_name="Maya", questionnaire={"q_2027_goal": "hbfhrbfhkbgf"}
            ))
            answers.pop("q_2027_goal")
            self.assertEqual(saved["questionnaire"], answers)
            persisted = json.loads(memory._profile_path(email).read_text(encoding="utf-8"))
            self.assertEqual(persisted["questionnaire"], answers)

    async def test_concurrent_and_repeated_requests_reuse_the_same_miro_board(self):
        email = "maya@example.com"
        transcript = [{"role": "user", "text": "A studio full of pottery wheels."},
                      {"role": "hero", "text": "What will your first class look like?"}]
        payload = server.BoardGeneratePayload(email=email, transcript=transcript)
        with TemporaryDirectory() as profiles, patch.object(memory, "SESSIONS_DIR", Path(profiles)), \
                patch.object(server, "MIRO_ACCESS_TOKEN", "test-token"), \
                patch.object(server, "GEMINI_API_KEY", ""), \
                patch.object(server, "create_miro_board", return_value=miro_board.BoardPublication(
                    "https://miro.com/app/board/test/", ("scene", "avatar")
                )) as publish:
            await server.save_onboarding(server.OnboardingPayload(
                email=email, user_name=PROFILE["user_name"], questionnaire=PROFILE["questionnaire"]
            ))
            first, duplicate = await asyncio.gather(server.generate_board(payload), server.generate_board(payload))
            restored = await server.generate_board(payload)
            profile = await server.get_user_profile(email)

        self.assertEqual(first, duplicate)
        self.assertEqual(first, restored)
        self.assertEqual(profile["miro_board_url"], first["miro_board_url"])
        self.assertEqual(profile["miro_images_added"], ["scene", "avatar"])
        self.assertEqual(publish.call_count, 1)


if __name__ == "__main__":
    unittest.main()


class OpenAIResponsesBoardTests(unittest.TestCase):
    def test_plan_creative_board_with_openai_merges_structured_output_and_handles_429(self):
        from unittest.mock import MagicMock, patch
        import os
        import board_images

        factual = {
            "user_name": "Janvi",
            "generation_mode": "factual",
            "facets": {"meaning_and_horizon": "AI education platform"},
            "editorial": {"ritual": "Morning walk"},
        }
        mock_ok = MagicMock(status_code=200)
        mock_ok.json.return_value = {
            "output_text": json.dumps({
                "character_name": "The Calm Educator",
                "affirmation": "I teach with clarity.",
                "movie_scene": "Warm studio light over notebooks.",
                "grounding_story": "Anchored in morning walks.",
            })
        }
        with patch.object(board_images.requests, "post", return_value=mock_ok) as post_mock:
            planned = board_images.plan_creative_board_with_openai(factual, api_key="sk-test", model="gpt-4.1-mini")
        self.assertEqual(planned["creative_provider"], "openai_responses")
        self.assertEqual(planned["character_name"], "The Calm Educator")
        self.assertEqual(post_mock.call_args.kwargs["json"]["model"], "gpt-4.1-mini")

        mock_429 = MagicMock(status_code=429)
        with patch.dict(os.environ, {"BOARD_FALLBACK_ENABLED": "false"}), patch.object(board_images.requests, "post", return_value=mock_429):
            fallback = board_images.plan_creative_board_with_openai(factual, api_key="sk-test")
        self.assertEqual(fallback, factual)

        held = {**factual, "generation_mode": "privacy_hold"}
        with patch.object(board_images.requests, "post") as no_call:
            self.assertEqual(board_images.plan_creative_board_with_openai(held, api_key="sk-test"), held)
            no_call.assert_not_called()
