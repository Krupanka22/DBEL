import React from "react";
import {Link} from "react-router-dom";

export default function Home() {
  return (
    <>
    <h2>Home Page</h2>
    <div className="d-flex gap-3">
    <Link to="/products" className="btn btn-primary">Add Products</Link>
     </div>
    </>
  )
}