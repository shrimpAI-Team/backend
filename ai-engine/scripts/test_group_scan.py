import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import torch
from PIL import Image

from group_species_verifier import LABELS, classify_dense_evidence, exclude_conflicting_group_labels, verifier_label
from predict import (GroupCandidate, check_group_body, confirm_group_tiles, group_box_on_image,
                     group_boxes_overlap, group_candidate, group_has_spanning_strips,
                     group_needs_tiles, group_scan_windows, locate_group_candidates,
                     merge_group_views, predict_group, recover_isolated_group_labels, refine_group_boxes, same_group_individual,
                     recover_unidentified_group_boxes, scan_crowded_group_center)


class GroupScanTest(unittest.TestCase):
    def test_dense_evidence_keeps_uncertain_species_unlabeled(self):
        neutral = dict.fromkeys(LABELS, 0.0)
        context = {**neutral, 'tom_su': .92}
        body = {**neutral, 'tom_tit': .41}
        self.assertIsNone(classify_dense_evidence(context, body, neutral, neutral, (.58, .55), .01, 80))
        self.assertEqual(classify_dense_evidence(context, body, neutral, neutral, (.58, .45), .01, 80), 'tom_tit')

    def test_dense_evidence_requires_support_before_using_whiteleg_head(self):
        neutral = dict.fromkeys(LABELS, 0.0)
        head = {**neutral, 'the_chan_trang': .78}
        self.assertIsNone(classify_dense_evidence(neutral, neutral, neutral, head, (.50, .51), .0, 80))
        self.assertEqual(classify_dense_evidence(neutral, neutral, head, head, (.50, .55), .0, 80), 'the_chan_trang')

    def test_empty_group_scan_retries_once_with_normalized_boxes(self):
        detection = {'species_id': 'the_chan_trang', 'species': 'Tôm thẻ chân trắng', 'box': [.1, .2, .4, .5]}
        unidentified = [[.5, .2, .7, .4], [.2, .5, .4, .6], [.3, .7, .5, .9], [.6, .5, .7, .8]]
        retry = ([detection], unidentified[:1], False, False)
        cases = [
            ((897, 672), ([], unidentified, False, False), retry, [(897, 672), (1600, 1199)], [detection], unidentified[:1]),
            ((897, 672), ([], unidentified, False, False), ([], [], False, False), [(897, 672), (1600, 1199)], [], unidentified),
            ((897, 672), ([], unidentified, False, False), RuntimeError('retry failed'), [(897, 672), (1600, 1199)], [], unidentified),
            ((897, 672), ([], [], False, False), ([], unidentified, False, False), [(897, 672), (1600, 1199)], [], unidentified),
            ((897, 672), ([], [], True, False), retry, [(897, 672)], [], []),
            ((897, 672), retry, None, [(897, 672)], [detection], unidentified[:1]),
            ((1600, 1200), ([], unidentified, False, False), retry, [(1600, 1200)], [], unidentified),
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'photo.png'
            for size, first, second, calls, detections, unidentified_boxes in cases:
                with self.subTest(size=size, first=first, second=second):
                    Image.new('RGB', size).save(path)
                    with patch.dict('predict.os.environ', {'SHRIMP_GROUP_MODEL_PATH': str(path)}), \
                            patch('predict.load_group_segmenter'), \
                            patch('predict.load_model', return_value=(Mock(), 'test-model')), \
                            patch('predict.scan_group_image', side_effect=[first, second]) as scan:
                        result = predict_group(path)
                    self.assertEqual([call.args[4].size for call in scan.call_args_list], calls)
                    self.assertEqual(result, {
                        'success': True, 'detections': detections,
                        'unidentified_count': len(unidentified_boxes), 'unidentified_boxes': unidentified_boxes,
                    })

    def test_crowded_scan_keeps_labels_and_adds_corroborated_unidentified_locations(self):
        detections = [
            {'species_id': 'tom_su', 'species': 'Tôm sú', 'box': box}
            for box in ([.4, .1, .65, .4], [.52, .41, .67, .68], [.88, .12, .97, .61])
        ]
        additional_box = [.11, .16, .34, .69]
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'group.png'
            Image.new('RGB', (950, 534)).save(path)
            with patch.dict('predict.os.environ', {'SHRIMP_GROUP_MODEL_PATH': str(path), 'SHRIMP_GROUP_LOCALIZER': '1'}), \
                    patch('predict.load_group_segmenter'), \
                    patch('predict.load_model', return_value=(Mock(), 'test-model')), \
                    patch('predict.scan_group_image', return_value=(detections, [], False, True)), \
                    patch('predict.recover_unidentified_group_boxes', return_value=[additional_box]) as recover:
                result = predict_group(path)
        self.assertEqual(result['detections'], detections)
        self.assertEqual(result['unidentified_count'], 1)
        self.assertEqual(result['unidentified_boxes'], [additional_box])
        self.assertEqual(recover.call_args.args[3], [detection['box'] for detection in detections])

    def test_large_portrait_scans_overlapping_regions(self):
        windows = list(group_scan_windows(1080, 1400))
        self.assertEqual(len(windows), 9)
        self.assertEqual(windows[0], (0, 0, 1080, 1400))
        self.assertGreater(windows[1][2], windows[2][0])
        self.assertGreater(windows[1][3], windows[3][1])
        self.assertEqual(windows[-1][2:], (1080, 1400))
        self.assertEqual(list(group_scan_windows(500, 640)), [(0, 0, 500, 640)])
        self.assertEqual(len(list(group_scan_windows(500, 640, force_tiles=True))), 9)

    def test_maps_box_to_original_coordinates_and_rejects_clipped_regions(self):
        window = (500, 250, 1000, 750)
        image_size = (1000, 1000)
        self.assertEqual(group_box_on_image((.2, .2, 1, .8), window, image_size), [.6, .35, 1, .65])
        self.assertIsNone(group_box_on_image((0, .2, .8, .8), window, image_size))
        self.assertIsNone(group_box_on_image((.2, .2, .8, 1), window, image_size))

    def test_tiles_still_scan_small_subjects_but_skip_closeups(self):
        large = [(0, 0, .5, .25), (.5, 0, 1, .25), (0, .4, .2, .9)]
        small = [(.7, .7, .8, .8)]
        self.assertTrue(group_needs_tiles([]))
        self.assertTrue(group_needs_tiles(large[:2]))
        self.assertTrue(group_needs_tiles(large + small * 4))
        self.assertFalse(group_needs_tiles(large + small))

    def test_spanning_strips_trigger_a_rescan_instead_of_closeup_classification(self):
        boxes = [[.1, 0, .35, 1], [.25, .02, .5, 1], [.55, 0, .8, .97]]
        self.assertFalse(group_has_spanning_strips(boxes[:2]))
        self.assertFalse(group_has_spanning_strips(boxes + [[.2, .2, .7, .7]] * 4))
        segmenter = object()
        image = Image.new('RGB', (778, 438))
        full = [(0.8, GroupCandidate(box, None, 0)) for box in boxes]
        with patch('predict.scan_group_view', return_value=full) as scan, \
                patch('predict.confirm_group_tiles', return_value=[]) as rescan:
            self.assertEqual(locate_group_candidates(segmenter, image), ([], True, True))
        scan.assert_called_once_with(segmenter, image, (0, 0, 778, 438), image.size)
        self.assertEqual(len(rescan.call_args.args[2]), 8)

    def test_tile_rescan_keeps_only_bodies_corroborated_in_rotated_view(self):
        image = Image.new('RGB', (1920, 1080))
        size = image.size
        body = group_candidate([.15, .2, .4, .3], [(0.16, .21), (.39, .23), (.28, .29)],
                               (0, 0, *size), size)
        false_box = group_candidate([.61, .55, .8, .95], [(.61, .55), (.8, .55), (.76, .94)],
                                    (0, 0, *size), size)
        rotated = GroupCandidate([.2, .6, .3, .85], np.rot90(body.silhouette), body.silhouette_area)
        opposite = group_candidate(rotated.box, [(.21, .61), (.299, .64), (.295, .85)],
                                   (0, 0, 1080, 1920), (1080, 1920))
        with patch('predict.scan_group_tiles', side_effect=[
            [(.9, false_box), (.8, body)],
            [(.9, rotated), (.8, opposite)],
        ]) as scan:
            groups = confirm_group_tiles(object(), image, [])
        self.assertEqual(len(groups), 1)
        self.assertIs(groups[0][0], body)
        self.assertEqual(scan.call_args_list[1].args[1].size, (1080, 1920))

    def test_matches_duplicate_and_fragment_while_keeping_neighboring_boxes(self):
        original = (.1, .2, .5, .4)
        self.assertTrue(group_boxes_overlap(original, (.12, .22, .51, .42)))
        self.assertTrue(group_boxes_overlap(original, (.2, .25, .3, .35)))
        self.assertFalse(group_boxes_overlap(original, (.4, .3, .7, .55)))

    def test_tile_rescan_can_use_mirror_when_rotation_finds_no_match(self):
        image = Image.new('RGB', (778, 438))
        window = (0, 0, 240, 240)
        body = group_candidate([.1, .1, .25, .2], [(0.1, 0.1), (.25, .12), (.2, .2)],
                               (0, 0, *image.size), image.size)
        with patch('predict.scan_group_tiles', side_effect=[[(.9, body)], []]), \
                patch('predict.scan_group_view', return_value=[(.8, body)]) as mirror:
            self.assertIs(confirm_group_tiles(object(), image, [window])[0][0], body)
        self.assertTrue(mirror.call_args.kwargs['flipped'])

    def test_closeup_discards_tiny_mask_supported_by_only_one_view(self):
        size = (480, 480)
        box = [.77, .55, .82, .59]
        fragment = group_candidate(box, [(.77, .55), (.82, .55), (.8, .58)], (0, 0, *size), size)
        view = [(.9, fragment)]
        self.assertEqual(merge_group_views([view], discard_isolated_fragments=True), [])
        groups = merge_group_views([view, view], discard_isolated_fragments=True)
        self.assertIs(groups[0][0], fragment)

    def test_small_body_must_support_the_selected_species(self):
        image = Image.new('RGB', (640, 640))
        window = (0, 0, *image.size)
        body = group_candidate([.4, .6, .48, .9], [(.41, .6), (.46, .66), (.44, .89)],
                               window, image.size)
        self.assertLess(body.silhouette_area, .015 * body.silhouette.size)
        classifier = Mock()
        classifier.predict.return_value = [
            SimpleNamespace(names={0: 'tom_su'}, probs=SimpleNamespace(top1=0, top1conf=.95))
        ]
        self.assertFalse(check_group_body(classifier, image, body, 'tom_cang_xanh', 80, small_body=True))
        self.assertTrue(check_group_body(classifier, image, body, 'tom_su', 80, small_body=True))

    def test_refined_location_requires_mask_for_an_unresolved_scan(self):
        image = Image.new('RGB', (800, 450))
        box = [.74, .14, .88, .61]
        other = [.2, .18, .34, .56]
        original = [(.9, box), (.8, other)]
        reflected = [(.9, [.12, .14, .26, .61]), (.8, [.66, .18, .8, .56])]
        # A mask containing the second box still has too much extra area to match it.
        masks = [(.9, GroupCandidate(box, None, 100)),
                 (.8, GroupCandidate([0, .1, .6, .9], None, 200))]
        classifier = Mock()
        classifier.predict.return_value = [
            SimpleNamespace(names={0: 'tom_su'}, probs=SimpleNamespace(top1=0, top1conf=.9))
        ] * 4
        with patch('predict.locate_group_bodies', side_effect=[original, reflected]), \
                patch('predict.scan_group_view', return_value=masks), \
                patch('predict.exclude_conflicting_group_labels', side_effect=lambda _, predictions, __: predictions):
            detections, remaining = refine_group_boxes(object(), classifier, image, 80, require_body_mask=True)
        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0]['box'], box)
        self.assertEqual(detections[0]['species_id'], 'tom_su')
        self.assertEqual(remaining, [])

    def test_crossing_bodies_with_same_box_remain_separate(self):
        window = (0, 0, 640, 640)
        box = [.1, .1, .9, .9]
        size = (640, 640)
        first = group_candidate(box, [(0.1, 0.15), (0.15, 0.1), (0.9, 0.85), (0.85, 0.9)], window, size)
        second = group_candidate(box, [(0.1, 0.85), (0.15, 0.9), (0.9, 0.15), (0.85, 0.1)], window, size)
        self.assertFalse(same_group_individual(first, second))
        self.assertTrue(same_group_individual(first, first))
        self.assertTrue(same_group_individual(first, group_candidate(box, (), window, size)))
        groups = merge_group_views([[(.9, first), (.85, second)], [(.8, first), (.75, second)]])
        self.assertEqual([len(group) for group in groups], [2, 2])
        self.assertIs(groups[0][0], first)
        self.assertIs(groups[1][0], second)

    def test_verifier_needs_agreement_and_only_promotes_validated_groups(self):
        logits = torch.zeros(3, len(LABELS))
        logits[:, LABELS.index('tom_dat')] = 12
        self.assertIsNone(verifier_label(logits, 80))
        logits[:] = 0
        logits[0, LABELS.index('tom_su')] = 40
        logits[1:, LABELS.index('tom_dat')] = 4
        self.assertIsNone(verifier_label(logits, 80))
        logits[:, LABELS.index('tom_su')] = 12
        self.assertEqual(verifier_label(logits, 80)[0], 'tom_su')

    def test_refinement_rejects_conflicting_species_labels(self):
        image = Image.new('RGB', (640, 640))
        candidate = GroupCandidate([.1, .1, .9, .9], None, 0)
        original = (candidate, 'tom_su', 95)
        conflict = (candidate, 'tom_cang_xanh', 95)
        logits = torch.zeros(2, 3, len(LABELS))
        logits[:, :, LABELS.index('tom_su')] = 12
        with patch('group_species_verifier.get_verifier', return_value=object()), \
                patch('group_species_verifier.score_boxes', return_value=logits):
            self.assertEqual(exclude_conflicting_group_labels(image, [original, conflict], 80), [original])

    def test_isolated_body_requires_an_independent_species_confirmation(self):
        image = Image.new('RGB', (320, 240))
        prompt = [.2, .2, .8, .7]
        outline = [(0.2, 0.2), (.45, .3), (.8, .7), (.45, .48)]
        classifier = Mock()
        classifier.predict.return_value = [
            SimpleNamespace(names={0: 'tom_su'}, probs=SimpleNamespace(top1=0, top1conf=.95))
        ] * 3
        with patch('predict.get_verifier', return_value=object()), \
                patch('predict.isolate_group_bodies', return_value=[(prompt, outline)]), \
                patch('predict.confirm_isolated_body', side_effect=[False, True]):
            self.assertEqual(recover_isolated_group_labels(classifier, image, [prompt], 80), [])
            predictions = recover_isolated_group_labels(classifier, image, [prompt], 80)
        self.assertEqual([prediction[1] for prediction in predictions], ['tom_su'])

    def test_center_scan_passes_only_new_boxes_confirmed_by_the_mirror(self):
        image = Image.new('RGB', (1000, 1000))
        previous = GroupCandidate([.32, .445, .44, .6725], None, 0)
        original = [(.8, [.2, .3, .4, .65]), (.7, [.6, .3, .8, .7]), (.7, [.2, 0, .3, .1])]
        mirrored = [(.8, [.6, .3, .8, .65]), (.7, [.2, .3, .4, .7]), (.7, [.7, 0, .8, .1])]
        with patch('predict.locate_group_bodies', side_effect=[original, mirrored]), \
                patch('predict.recover_isolated_group_labels', return_value=[]) as recover:
            self.assertEqual(scan_crowded_group_center(None, image, [(previous, 'tom_su', 90)], 80), [])
        proposals = recover.call_args.args[2]
        self.assertEqual(len(proposals), 1)
        np.testing.assert_allclose(proposals[0], [.56, .445, .68, .705])
        self.assertTrue(recover.call_args.kwargs['align_body'])

    def test_crowded_recovery_requires_a_mask_and_shrimp_presence_without_duplicating_boxes(self):
        image = Image.new('RGB', (640, 480))
        existing = [.65, .1, .9, .45]
        shrimp = [.1, .15, .35, .45]
        other = [.5, .55, .8, .9]
        masks = [
            (existing, [(0.66, 0.12), (0.88, 0.12), (0.88, 0.4)]),
            (shrimp, [(0.11, 0.16), (0.33, 0.16), (0.33, 0.44)]),
            (other, [(0.51, 0.56), (0.79, 0.56), (0.79, 0.88)]),
        ]
        with patch('predict.locate_corroborated_group_region', return_value=[shrimp, other]) as locate, \
                patch('predict.isolate_group_bodies', return_value=masks), \
                patch('predict.assess_presence', side_effect=[{'status': 'shrimp'}, {'status': 'no_shrimp'}]) as presence:
            self.assertEqual(recover_unidentified_group_boxes(Mock(), 'model', image, [existing]), [shrimp])
        self.assertEqual(locate.call_count, 1)
        self.assertLess(locate.call_args.args[1][0], .5)
        self.assertEqual(presence.call_count, 2)


if __name__ == '__main__':
    unittest.main()
