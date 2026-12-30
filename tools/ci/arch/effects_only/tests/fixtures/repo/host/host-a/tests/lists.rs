//! Tests are scanned too; this one pushes only onto a Vec.

#[test]
fn a_list_grows() {
    let mut items = vec![1];
    items.push(2);
    assert_eq!(items.len(), 2);
}
